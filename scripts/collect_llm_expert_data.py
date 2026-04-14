import sys
import json
import numpy as np
from pathlib import Path
import argparse
from datetime import datetime

# Adjust path context
project_root = Path(__file__).resolve().parents[1]
sys.path.append(str(project_root))

from kernel_tuner.strategies.rl.envs.kernel_env import KernelGenericEnv
from kernel_tuner.strategies.llm import LLMStrategy
from kernel_tuner.config import settings

def collect_data(n_episodes=5, output_file="llm_expert_data.npz"):
    print("Initializing Environment...")
    env = KernelGenericEnv()
    
    # Load search space manually to pass to LLM
    with open(env.search_space_path, "r") as f:
        search_space = json.load(f)
        
    print("Initializing LLM Strategy...")
    # Check connection first
    from kernel_tuner.utils.llm_provider import LLMProvider
    if not LLMProvider.check_connection():
        print("Error: Could not connect to LLM provider. Check .env settings.")
        return

    llm_strategy = LLMStrategy(search_space)
    
    # Data containers for Trajectories
    # Stable-Baselines3 imitation expects: obs, acts, infos, terminal, rewards (optional)
    obs_list = []
    acts_list = []
    rewards_list = []
    episode_starts_list = []
    
    # We will treat each suggestion as a 1-step episode for simplicity in this bandit-like setting,
    # or continuous if the environment state evolves (though KernelGenericEnv is mostly stateless/bandit).
    
    obs, _ = env.reset()
    
    for i in range(n_episodes):
        print(f"\n--- Episode {i+1}/{n_episodes} ---")
        
        # 1. Ask LLM for params
        print("Querying LLM...")
        suggested_params = llm_strategy.suggest_params()
        
        if not suggested_params:
            print("LLM returned empty suggestions, skipping.")
            continue
            
        print(f"LLM Suggested: {suggested_params}")
        
        # 2. Encode params to Action Space [-1, 1]
        action = env.encode_action(suggested_params)
        
        # 3. Step Environment (Apply params + Benchmark)
        print("Applying configuration and benchmarking...")
        # Step takes normalized action
        next_obs, reward, terminated, truncated, info = env.step(action)
        done = terminated or truncated
        
        print(f"Result Reward: {reward}")
        
        # 4. Report back to LLM history
        llm_strategy.report_result(suggested_params, {"score": reward})
        
        # 5. Store Data
        # We store the State (Obs) and the Expert Action
        obs_list.append(obs)
        acts_list.append(action)
        rewards_list.append(reward)
        episode_starts_list.append(True) # Assuming 1-step episodes for bandit problem
        
        obs = next_obs
        if done:
            obs, _ = env.reset()
            
    env.close()
    
    # Save to .npz format compatible with Imitation Library
    # Keys: obs, acts, infos, terminal, rewards
    print(f"Saving {len(obs_list)} transitions to {output_file}...")
    np.savez(
        output_file,
        obs=np.array(obs_list),
        acs=np.array(acts_list),
        rewards=np.array(rewards_list),
        episode_starts=np.array(episode_starts_list)
    )
    print("Done.")

if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--episodes", type=int, default=5, help="Number of LLM trials to run")
    parser.add_argument("--output", type=str, default="data/llm_demonstrations.npz", help="Output .npz file")
    args = parser.parse_args()
    
    # Ensure output dir exists
    output_path = Path(args.output)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    
    collect_data(n_episodes=args.episodes, output_file=str(output_path))
