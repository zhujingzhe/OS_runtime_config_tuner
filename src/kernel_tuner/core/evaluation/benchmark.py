import re


class ApacheBenchmark:
    def __init__(self, ssh_client):
        self.ssh = ssh_client

    def run(self) -> float:
        # 预热一次 (可选)
        self.ssh.exec("ab -n 10000 -c 10 http://localhost/")

        # 正式测试
        cmd = "ab -n 1000000 -c 50 -k http://localhost/"
        print(f"[Eval] Running: {cmd}")
        res = self.ssh.exec(cmd)

        if res.rc != 0:
            print(f"[Eval] Benchmark failed: {res.stdout}")
            return 0.0

        # 解析 Requests per second
        # 输出示例: Requests per second:    136704.04 [#/sec] (mean)
        match = re.search(r"Requests per second:\s+([\d\.]+)", res.stdout)
        if match:
            rps = float(match.group(1))
            print(f"[Eval] Result: {rps} RPS")
            return rps
        else:
            print("[Eval] Could not parse RPS from output")
            return 0.0
