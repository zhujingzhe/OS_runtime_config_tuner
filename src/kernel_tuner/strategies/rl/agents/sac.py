from typing import Dict, Any, Optional
import gymnasium as gym
try:
    from stable_baselines3 import SAC
except ImportError:
    SAC = None

from ..base import RLStrategy

class SACAgent(RLStrategy):
    def __init__(self, env: gym.Env, **kwargs):
        super().__init__(env)
        if SAC is None:
            raise ImportError("Please install stable-baselines3 to use SACAgent.")
        
        # SAC requires continuous action space
        self.model = SAC("MlpPolicy", env, **kwargs)

    def train(self, total_timesteps: int):
        self.model.learn(total_timesteps=total_timesteps)

    def load_state(self, path: str):
        self.model = SAC.load(path, env=self.env)
