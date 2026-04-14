try:
    from imitation.algorithms import bc
    from imitation.data.types import TrajectoryWithRew
    from imitation.data import rollout
    import numpy as np
except ImportError:
    bc = None

from ..base import RLStrategy

class IRAgent(RLStrategy):
    def __init__(self, env: gym.Env, expert_data_path: str, algo="bc", **kwargs):
        super().__init__(env)
        self.expert_data_path = expert_data_path
        self.algo = algo
        self.model = None

        if bc is None:
            raise ImportError("Please install imitation library: pip install imitation")
        
        # Load Expert Data
        print(f"Loading expert data from {expert_data_path}...")
        data = np.load(expert_data_path, allow_pickle=True)
        
        # Reconstruct transitions for BC
        # imitation library expects list of Trajectories or Transitions
        # We collected simple transitions
        
        obs = data['obs']
        acts = data['acs']
        
        # Simple BC implementation using stable-baselines3 PPO policy as base
        from stable_baselines3.common.vec_env import DummyVecEnv
        import tempfile
        
        # BC needs a transitions loader. 
        # For simplicity, we feed it a custom transitions structure or dataset.
        from imitation.data.types import Transitions
        
        # Flatten if needed (though our collection script produces flat arrays for 1-step episodes)
        # Assuming KernelGenericEnv state shape matches
        
        # Ensure obs is float32
        obs = obs.astype(np.float32)
        acts = acts.astype(np.float32)
        
        self.transitions = Transitions(
            obs=obs,
            acts=acts,
            infos=np.array([{} for _ in range(len(obs))]),
            next_obs=obs, # Wrong for multi-step, acceptable for 1-step bandit
            dones=np.ones(len(obs), dtype=bool) # All done
        )
        
        from stable_baselines3 import PPO
        # Initialize the policy (student)
        self.policy = PPO("MlpPolicy", env).policy
        
        self.bc_trainer = bc.BC(
            observation_space=env.observation_space,
            action_space=env.action_space,
            demonstrations=self.transitions,
            policy=self.policy,
        )

    def train(self, total_timesteps: int):
        if self.algo == "bc":
            print(f"Training BC for {total_timesteps} epochs/steps...")
            # BC uses 'n_epochs' or 'n_batches', total_timesteps is loose mapping here
            self.bc_trainer.train(n_epochs=total_timesteps) # Treating argument as epochs for BC
        else:
            print(f"Algo {self.algo} not implemented yet.")
            
    def load_state(self, path: str):
         # Load policy weights
         pass
