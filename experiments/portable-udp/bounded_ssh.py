"""Run a single unattended validation command with a wall-clock deadline."""
import argparse
import subprocess
import sys


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--timeout", type=int, default=30)
    parser.add_argument("--bind", required=True)
    parser.add_argument("host")
    parser.add_argument("command")
    args = parser.parse_args()
    command = [
        "ssh.exe", "-n", "-T", "-b", args.bind, "-o", "BatchMode=yes",
        "-o", "ConnectTimeout=6", "-o", "ServerAliveInterval=3",
        "-o", "ServerAliveCountMax=2", args.host, args.command,
    ]
    try:
        return subprocess.run(command, timeout=args.timeout).returncode
    except subprocess.TimeoutExpired:
        print(f"SSH exceeded {args.timeout}s", file=sys.stderr)
        return 124


if __name__ == "__main__":
    sys.exit(main())
