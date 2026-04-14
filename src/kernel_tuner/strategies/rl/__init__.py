from typing import Dict, Type
from .base import RLStrategy
from .agents.ppo import PPOAgent
from .agents.sac import SACAgent
from .agents.imitation import IRAgent

AGENTS: Dict[str, Type[RLStrategy]] = {
    "ppo": PPOAgent,
    "sac": SACAgent,
    "ir": IRAgent,
}

def create_agent(agent_name: str, env, **kwargs) -> RLStrategy:
    """Factory function to create an RL agent."""
    if agent_name not in AGENTS:
        raise ValueError(f"Unknown agent: {agent_name}. Available: {list(AGENTS.keys())}")
    
    return AGENTS[agent_name](env, **kwargs)
