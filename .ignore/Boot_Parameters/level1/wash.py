import openai
import re
import os
import json
import time
import argparse


# LLM 配置
API_KEY = "sk-ATv1IROcCtpKyOKXNYZi41gYEq8F3zjrEbr2bW6a3JZy4aj7"
BASE_URL = "https://aigc.x-see.cn/v1/"

# 获取脚本所在目录
SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))


class Chat:
    def __init__(self, model_name):
        self.conversation_list = []
        self.model_name = model_name

    def ask(self, prompt):
        self.conversation_list.append({"role": "user", "content": prompt})
        openai.api_key = API_KEY
        openai.base_url = BASE_URL

        try:
            response = openai.chat.completions.create(
                model=self.model_name, messages=self.conversation_list, temperature=1.0
            )
            answer = response.choices[0].message.content
            self.conversation_list.append({"role": "assistant", "content": answer})
            return answer
        except Exception as e:
            print(f"LLM Error: {e}")
            return ""
