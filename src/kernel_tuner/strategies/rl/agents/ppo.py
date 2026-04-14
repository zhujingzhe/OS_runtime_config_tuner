from typing import Dict, Any, Optional
import gymnasium as gym
try:
    from stable_baselines3 import PPO
except ImportError:
    PPO = None

from ..base import RLStrategy

class PPOAgent(RLStrategy):
    def __init__(self, env: gym.Env, **kwargs):
        super().__init__(env)
        if PPO is None:
            raise ImportError("Please install stable-baselines3 to use PPOAgent.")
        
        self.model = PPO("MlpPolicy", env, **kwargs)

    def train(self, total_timesteps: int):
        self.model.learn(total_timesteps=total_timesteps)
    
    def load_state(self, path: str):
        self.model = PPO.load(path, env=self.env)
