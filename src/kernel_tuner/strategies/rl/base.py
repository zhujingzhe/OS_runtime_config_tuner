from abc import abstractmethod
from typing import Dict, Any, Optional
import os

from ...core.abstractions import BaseStrategy
import gymnasium as gym

class RLStrategy(BaseStrategy):
    """
    Base class for RL-based strategies.
    Wraps an RL agent (e.g. from Stable Baselines 3) and an Environment.
    """
    
    def __init__(self, env: gym.Env, model_path: Optional[str] = None):
        self.env = env
        self.model = None
        self.model_path = model_path
    
    @abstractmethod
    def train(self, total_timesteps: int):
        """Train the agent."""
        pass

    def suggest_params(self, context: Optional[Dict] = None) -> Dict[str, Any]:
        """
        In RL, 'suggesting params' usually means taking an action in the environment.
        However, if we are in inference mode, we predict action from observation.
        """
        if self.model is None:
            raise ValueError("Model not initialized. Call initialize() or load_state().")
        
        # This assumes context contains the current observation 'obs'
        # Or we can fetch it from env if it's stateful and currently running.
        obs = context.get("observation") if context else None
        if obs is None:
             # If we don't have an obs, maybe we reset the env?
             # But usually suggest_params is called in a loop.
             pass

        action, _ = self.model.predict(obs, deterministic=True)
        return action

    def save_state(self, path: str):
        if self.model:
            self.model.save(path)

    def load_state(self, path: str):
        pass
