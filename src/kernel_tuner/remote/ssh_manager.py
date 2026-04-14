from __future__ import annotations

import os
import time
import socket
from dataclasses import dataclass

import paramiko
from scp import SCPClient


@dataclass
class ExecResult:
    rc: int
    stdout: str  # <--- 修改这里：从 out 改为 stdout


class SSHManager:
    """统一的 SSH 管理器（paramiko + scp）。

    目标：runner / remote_runner / kernel_test 复用同一套连接与传输逻辑。
    """

    def __init__(
        self,
        host: str,
        port: int,
        username: str,
        password: str | None = None,
        key_filename: str | None = None,
        connect_timeout: float | None = None,
    ):
        self.host = host
        self.port = port
        self.username = username
        self.password = password
        self.key_filename = key_filename
        self.connect_timeout = connect_timeout
        self.client = paramiko.SSHClient()
        self.client.set_missing_host_key_policy(paramiko.AutoAddPolicy())

    def connect(self) -> None:
        kwargs = {"hostname": self.host, "port": self.port, "username": self.username}
        if self.password:
            kwargs["password"] = self.password
        if self.key_filename:
            kwargs["key_filename"] = self.key_filename
        if isinstance(self.connect_timeout, (int, float)):
            kwargs["timeout"] = self.connect_timeout
        self.client.connect(**kwargs)

    def close(self) -> None:
        try:
            self.client.close()
        except Exception:
            pass

    def exec(
        self,
        command: str,
        sudo: bool = False,
        stream: bool = False,
        timeout: float | None = None,
    ) -> ExecResult:
        """执行远程命令。

        - sudo=True 且提供 password 时，会用 sudo -S
        - stream=True 时实时打印输出，同时也会收集到 out
        - timeout: 命令等待超时时间(秒)
        """
        if sudo and self.password:
            command = f"echo {self.password} | sudo -S {command}"

        # 合并 stderr 到 stdout，保证上层解析时不漏
        command = f"{command} 2>&1"

        try:
            stdin, stdout, stderr = self.client.exec_command(command, timeout=timeout)

            if timeout:
                stdout.channel.settimeout(timeout)

            chunks: list[str] = []
            if stream:
                while True:
                    try:
                        line = stdout.readline()
                        if not line:
                            break
                        print(line.rstrip("\n"))
                        chunks.append(line)
                    except socket.timeout:
                        raise TimeoutError(f"SSH command timed out after {timeout}s")
            else:
                try:
                    read_content = stdout.read().decode(errors="ignore")
                    chunks.append(read_content)
                except socket.timeout:
                    raise TimeoutError(f"SSH command timed out after {timeout}s")

            rc = stdout.channel.recv_exit_status()
            out_str = "".join(chunks)

            return ExecResult(rc=rc, stdout=out_str)

        except (socket.timeout, TimeoutError) as e:
            # Re-raise as TimeoutError for consistency
            raise TimeoutError(f"SSH execution timed out: {e}")
        except Exception as e:
            # Propagate other errors or wrap?
            # For now propagate
            raise e

    def upload_file(self, local_path: str, remote_path: str) -> None:
        with SCPClient(self.client.get_transport()) as scp:
            scp.put(local_path, remote_path)

    def download_file(self, remote_path: str, local_path: str) -> None:
        os.makedirs(os.path.dirname(os.path.abspath(local_path)), exist_ok=True)
        with SCPClient(self.client.get_transport()) as scp:
            scp.get(remote_path, local_path)

    def download_directory(self, remote_dir: str, local_dir: str) -> None:
        """递归下载远程目录下所有文件到本地目录。"""
        import posixpath
        import stat

        os.makedirs(local_dir, exist_ok=True)
        sftp = self.client.open_sftp()

        def _recursive(sftp, remote_path, local_path):
            for entry in sftp.listdir_attr(remote_path):
                rpath = posixpath.join(remote_path, entry.filename)
                lpath = os.path.join(local_path, entry.filename)
                if stat.S_ISDIR(entry.st_mode):
                    os.makedirs(lpath, exist_ok=True)
                    _recursive(sftp, rpath, lpath)
                else:
                    sftp.get(rpath, lpath)

        _recursive(sftp, remote_dir, local_dir)
        sftp.close()

    def wait_for_reboot(
        self, initial_sleep_s: int = 40, retry_sleep_s: int = 20
    ) -> None:
        self.close()
        time.sleep(initial_sleep_s)
        while True:
            try:
                self.connect()
                return
            except Exception:
                time.sleep(retry_sleep_s)
