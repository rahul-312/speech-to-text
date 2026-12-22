"""Build and smoke-test a disposable production image with local Docker."""

import secrets
import subprocess
import time
from contextlib import ExitStack
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def docker(*args, stdin=None):
    return subprocess.run(
        ["docker", *args], input=stdin, text=True, check=True, cwd=ROOT
    )


def main():
    name = "asr-check-" + secrets.token_hex(6)
    docker("build", "-t", name, ".")
    with ExitStack() as cleanup:
        cleanup.callback(docker, "image", "rm", name)
        docker("network", "create", "--internal", name)
        cleanup.callback(docker, "network", "rm", name)
        password = secrets.token_hex(24)
        db = name + "-db"
        docker(
            "run",
            "-d",
            "--rm",
            "--name",
            db,
            "--network",
            name,
            "-e",
            "POSTGRES_PASSWORD=" + password,
            "postgres:16",
        )
        cleanup.callback(docker, "rm", "-f", db)
        for _ in range(45):
            try:
                docker("exec", db, "pg_isready", "-h", "127.0.0.1", "-U", "postgres")
                break
            except subprocess.CalledProcessError:
                time.sleep(1)
        else:
            raise TimeoutError("PostgreSQL failed to start")
        docker(
            "run",
            "-d",
            "--rm",
            "--name",
            name,
            "--network",
            name,
            "--tmpfs",
            "/tmp:rw,mode=1777",
            "-e",
            f"DATABASE_URL=postgresql://postgres:{password}@{db}/postgres",
            "-e",
            "SECRET_KEY=" + secrets.token_hex(32),
            "-e",
            "CHECK_USERNAME=smoke",
            "-e",
            "CHECK_PASSWORD=" + password,
            "-e",
            "DJANGO_SUPERUSER_PASSWORD=" + password,
            "-e",
            "WEB_CONCURRENCY=2",
            "-e",
            "FORWARDED_ALLOW_IPS=127.0.0.1",
            name,
        )
        try:
            for _ in range(45):
                try:
                    docker(
                        "exec",
                        name,
                        "python",
                        "-c",
                        "import socket; socket.create_connection(('127.0.0.1', 8000), 1)",
                    )
                    break
                except subprocess.CalledProcessError:
                    time.sleep(1)
            else:
                raise TimeoutError("Container failed to start")
            docker("exec", name, "python", "manage.py", "check", "--deploy")
            docker(
                "exec",
                "-i",
                name,
                "python",
                "-",
                stdin="""
import os
from http.client import HTTPConnection
assert os.getuid() != 0
for path, expected, secure in [
    ('/api/health', 301, False), ('/api/health', 200, True),
    ('/', 200, True), ('/api/transcriptions', 403, True),
]:
    conn = HTTPConnection('127.0.0.1', 8000, timeout=5)
    headers = {}
    if secure:
        headers['X-Forwarded-Proto'] = 'https'
    conn.request('GET', path, headers=headers)
    response = conn.getresponse()
    assert response.status == expected, (path, response.status)
    if secure:
        assert response.getheader('Strict-Transport-Security') == 'max-age=3600'
    conn.close()
""",
            )
            docker(
                "exec",
                name,
                "python",
                "manage.py",
                "createsuperuser",
                "--noinput",
                "--username=smoke",
                "--email=smoke@example.invalid",
            )
            docker(
                "exec",
                "-i",
                "-w",
                "/app",
                name,
                "python",
                "-",
                stdin=(ROOT / "scripts/check_streaming.py").read_text("utf-8"),
            )
        finally:
            docker("rm", "-f", name)


if __name__ == "__main__":
    main()
