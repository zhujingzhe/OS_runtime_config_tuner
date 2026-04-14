import json
from typing import Dict, Any, Optional, List
from ..core.abstractions import BaseStrategy
from ..utils.llm_provider import LLMProvider
from ..config import settings

class LLMStrategy(BaseStrategy):
    """
    Parameter selection strategy driven by an LLM (Large Language Model).
    Uses prompts to solicit configuration suggestions.
    """

    def __init__(self, search_space: Dict[str, Any]):
        self.search_space = search_space
        self.history = []
        self.system_prompt = self._build_system_prompt()

    def initialize(self, search_space: Dict[str, Any], history: Optional[List[Dict]] = None):
        self.search_space = search_space
        if history:
            self.history = history

    def _build_system_prompt(self) -> str:
        """
        Constructs the system prompt describing the task and search space.
        """
        prompt = (
            "You are an expert Linux Kernel Performance Tuning engineer.\n"
            "Your goal is to optimize kernel parameters to maximize the throughput of a web server (Apache).\n"
            "You will be provided with the current best configuration and the tunable parameter space.\n"
            "Please analyze the parameter definitions and suggest a specific configuration.\n\n"
            "### Output Format\n"
            "You MUST return a valid JSON object strictly containing the parameter key-value pairs.\n"
            "Example: {\"net.core.somaxconn\": 4096, \"vm.swappiness\": 10}\n"
            "Do NOT include any markdown formatting (like ```json), explanations, or comments in the response.\n\n"
            "### Tunable Parameters Space\n"
        )
        
        # Compact representation of search space to save tokens
        for name, info in self.search_space.items():
            if info["type"] == "int":
                prompt += f"- {name}: int range [{info.get('min')}, {info.get('max')}]\n"
            elif info["type"] == "categorical":
                prompt += f"- {name}: choices {info.get('choices')}\n"
                
        return prompt

    def suggest_params(self, context: Optional[Dict] = None) -> Dict[str, Any]:
        """
        Query LLM for a parameter suggestion.
        """
        # Construct User Prompt with context
        user_content = "Please suggest a configuration.\n"
        
        if self.history:
            # Include top-k best historical runs
            sorted_history = sorted(self.history, key=lambda x: x.get("score", 0), reverse=True)
            top_k = sorted_history[:3]
            user_content += "### Top Previous Configurations (Reference)\n"
            for run in top_k:
                user_content += f"Params: {json.dumps(run['params'])}, Score: {run['score']}\n"
                
        # Call LLM
        messages = [
            {"role": "system", "content": self.system_prompt},
            {"role": "user", "content": user_content}
        ]
        
        response_text = LLMProvider.query(messages, temperature=settings.llm.temperature)
        
        # Parse JSON
        try:
            # Clean up potential markdown code blocks if LLM ignores instructions
            clean_text = response_text.strip()
            if clean_text.startswith("```"):
                clean_text = clean_text.split("\n", 1)[1]
            if clean_text.endswith("```"):
                clean_text = clean_text.rsplit("\n", 1)[0]
            if clean_text.startswith("json"): # Common in llama3
                clean_text = clean_text[4:]
                
            params = json.loads(clean_text)
            
            # Validate params against search_space logic could be added here
            return params
        except json.JSONDecodeError as e:
            print(f"Failed to parse LLM Response: {response_text}")
            # Fallback or retry logic could go here
            return {}

    def report_result(self, params: Dict[str, Any], metrics: Dict[str, float]):
        self.history.append({
            "params": params,
            "score": metrics.get("score", 0)
        })

    def save_state(self, path: str):
        pass

    def load_state(self, path: str):
        pass
