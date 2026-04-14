from openai import OpenAI

# 初始化客户端
# 如果是本地转发（方法A），用 "http://localhost:8000/v1"
# 如果是直接连接服务器（方法B），用 "http://g0045:8000/v1" (或换成IP)
client = OpenAI(
    # 假设 IP 是 192.168.1.100，请替换为实际 IP
    base_url="http://180.163.192.105:8000/v1",
    api_key="EMPTY"
)
# 发送请求
response = client.chat.completions.create(
    model="llama-3.3-70b",                # 对应启动脚本中的 --served-model-name
    messages=[
        {"role": "system", "content": "You are a helpful assistant."},
        {"role": "user", "content": "你好，请介绍一下你自己。"}
    ],
    temperature=0.7,
    max_tokens=500
)

# 打印结果
print("-" * 30)
print(response.choices[0].message.content)
print("-" * 30)