import sys
from pathlib import Path
import os

# Add project root to path
project_root = Path(__file__).resolve().parents[2]
sys.path.append(str(project_root))

from strategies.rl.env import KernelGenericEnv

try:
    from stable_baselines3 import PPO
except ImportError:
    print(
        "Please install stable-baselines3: pip install stable-baselines3 shimmy gymnasium"
    )
    sys.exit(1)


def main():
    print("Initializing Kernel Tuning Environment...")
    env = KernelGenericEnv()

    # PPO hyperparameters tuned for very expensive steps
    # We want to update frequently because data is scarce and expensive
    model = PPO(
        "MlpPolicy",
        env,
        verbose=1,
        learning_rate=0.0003,
        n_steps=10,  # Update after every 10 trials
        batch_size=5,  # Small batch size
        n_epochs=10,  # Train more on the collected data
        gamma=0.99,
        gae_lambda=0.95,
        ent_coef=0.05,  # Encourages exploration
    )

    print("Starting PPO training loop...")
    print("Press Ctrl+C to stop training safely.")

    try:
        # Run for 500 trials
        model.learn(total_timesteps=500)
        model.save("strategies/rl/ppo_kernel_tuner_final")
        print("Training completed. Model saved.")

    except KeyboardInterrupt:
        print("\nTraining interrupted by user.")
        model.save("strategies/rl/ppo_kernel_tuner_interrupted")
        print("Model saved.")

    finally:
        env.close()


if __name__ == "__main__":
    main()
