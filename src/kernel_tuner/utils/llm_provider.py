from typing import List, Dict, Any, Optional
from openai import OpenAI
from ..config import settings

class LLMProvider:
    _client: Optional[OpenAI] = None

    @classmethod
    def get_client(cls) -> OpenAI:
        """
        Returns a singleton OpenAI client configured with project settings.
        """
        if cls._client is None:
            cls._client = OpenAI(
                base_url=settings.llm.base_url,
                api_key=settings.llm.api_key
            )
        return cls._client

    @classmethod
    def query(cls, 
              messages: List[Dict[str, str]], 
              temperature: Optional[float] = None,
              model: Optional[str] = None) -> str:
        """
        Helper method to send a query to the LLM.
        
        Args:
            messages: List of message dicts i.e. [{"role": "user", "content": "..."}]
            temperature: Override default temperature
            model: Override default model name
            
        Returns:
            The content of the assistant's response.
        """
        client = cls.get_client()
        
        # Use settings defaults if overrides not provided
        request_model = model or settings.llm.model_name
        request_temp = temperature if temperature is not None else settings.llm.temperature
        
        try:
            response = client.chat.completions.create(
                model=request_model,
                messages=messages,
                temperature=request_temp,
            )
            return response.choices[0].message.content
        except Exception as e:
            # Handle API errors, connection errors etc.
            print(f"LLM API Error: {e}")
            raise e

    @classmethod
    def check_connection(cls) -> bool:
        """
        Verify that the client can connect to the configured provider.
        """
        try:
            # Try to list models (lightweight call supported by most providers)
            cls.get_client().models.list()
            return True
        except Exception as e:
            print(f"Connection check failed for {settings.llm.base_url}: {e}")
            return False
