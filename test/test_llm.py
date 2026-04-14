from openai import OpenAI

# 初始化客户端
# base_url: 你的服务器IP地址 + 端口8000 + /v1
# api_key: vLLM 默认不需要鉴权，填 "EMPTY" 即可
client = OpenAI(
    base_url="http://180.163.192.105:8000/v1",  # 记得替换 <服务器IP> 为实际 IP，如果是本机测则用 localhost
    api_key="EMPTY",
)

# 发送请求
response = client.chat.completions.create(
    model="llama-3.3-70b",  # 必须与脚本中的 --served-model-name 保持一致
    messages=[
        # {"role": "system", "content": "You are a helpful assistant."},
        {"role": "user", "content": "对于提高系统性能，你认为调整内核参数 mitigations 的值是 off 还是 auto 还是 auto,nosmt"},
    ],
    temperature=0.7,
    max_tokens=1024,
)

print(response.choices[0].message.content)