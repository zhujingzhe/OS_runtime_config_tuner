import sys
import os
from pathlib import Path
import time

# Add project root to path
# File is in strategies/rl/train_ppo_sysctl.py -> root is ../../../
project_root = Path(__file__).resolve().parents[2]
sys.path.append(str(project_root))

from strategies.rl.env_sysctl import SysctlEnv, NetworkCrashError

try:
    from stable_baselines3 import PPO
    from stable_baselines3.common.callbacks import CheckpointCallback
except ImportError:
    print(
        "Please install stable-baselines3: pip install stable-baselines3 shimmy gymnasium"
    )
    sys.exit(1)


def ensure_dir(path):
    if not os.path.exists(path):
        os.makedirs(path)


def main():
    print("Initializing Sysctl Tuning Environment...")
    # Initialize environment
    # Ensure you have configured 'tools/remote/remote_config.json' or environment variables for SSH
    env = SysctlEnv()

    # Create directories for logs and models
    log_dir = project_root / "strategies" / "rl" / "logs"
    model_dir = project_root / "strategies" / "rl" / "models"
    ensure_dir(log_dir)
    ensure_dir(model_dir)

    # Checkpoint callback to save model periodically
    checkpoint_callback = CheckpointCallback(
        save_freq=50, save_path=str(model_dir / "checkpoints"), name_prefix="ppo_sysctl"
    )

    # --- Phase 1: Stable Exploration ---
    # n_steps=40: Collect more samples to average out noise initially
    print("=== Phase 1: Stable Exploration (0-2000 steps) ===")
    print("Configuration: n_steps=40, batch_size=20")

    model_phase1 = PPO(
        "MlpPolicy",
        env,
        verbose=1,
        device="cuda",
        learning_rate=0.0001,
        n_steps=40,  # 40 steps per update
        batch_size=20,
        n_epochs=10,
        gamma=0.99,
        gae_lambda=0.95,
        clip_range=0.2,
        ent_coef=0.05,
        tensorboard_log=str(log_dir / "tensorboard_phase1"),
    )

    current_model = model_phase1

    try:
        # Train Phase 1
        model_phase1.learn(
            total_timesteps=2000, callback=checkpoint_callback, tb_log_name="PPO_Phase1"
        )

        # Save intermediate
        phase1_path = model_dir / "ppo_sysctl_phase1_done"
        model_phase1.save(str(phase1_path))
        print(f"Phase 1 completed. Model saved to {phase1_path}")

        # --- Phase 2: Frequent Updates ---
        # n_steps=10: Update more frequently for fine-tuning
        print("=== Phase 2: Frequent Updates (2000-4000 steps) ===")
        print("Configuration: n_steps=10, batch_size=10 (Transferring weights...)")

        # Initialize Phase 2 model
        model_phase2 = PPO(
            "MlpPolicy",
            env,
            verbose=1,
            device="cuda",
            learning_rate=0.0001,
            n_steps=10,  # 10 steps per update as requested
            batch_size=10,  # Batch size must be <= n_steps
            n_epochs=10,
            gamma=0.99,
            gae_lambda=0.95,
            clip_range=0.2,
            ent_coef=0.05,
            tensorboard_log=str(log_dir / "tensorboard_phase2"),
        )

        # Transfer weights from Phase 1 -> Phase 2
        model_phase2.set_parameters(model_phase1.get_parameters())

        current_model = model_phase2

        # Train Phase 2
        model_phase2.learn(
            total_timesteps=2000, callback=checkpoint_callback, tb_log_name="PPO_Phase2"
        )

        final_path = model_dir / "ppo_sysctl_final"
        model_phase2.save(str(final_path))
        print(f"Training completed. Final model saved to {final_path}")

    except (KeyboardInterrupt, NetworkCrashError) as e:
        if isinstance(e, NetworkCrashError):
            print(f"\nCRITICAL ERROR: {e}")
            print("Saving model state before exit...")
            filename = "ppo_sysctl_crashed"
        else:
            print("\nTraining interrupted by user.")
            filename = "ppo_sysctl_interrupted"

        save_path = model_dir / filename
        if current_model:
            current_model.save(str(save_path))
        print(f"Model saved to {save_path}")

    finally:
        env.close()


if __name__ == "__main__":
    main()
