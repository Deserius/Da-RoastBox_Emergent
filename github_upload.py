from pathlib import Path
import subprocess
import sys
import os

# =====================
# CONFIG
# =====================

PROJECT = r"C:\Users\Refurbished\Downloads\da_roastbox_source (18)\da_roastbox"

REMOTE = "https://github.com/Deserius/Da-RoastBox_Emergent.git"

GIT_NAME = "Deserius"
GIT_EMAIL = "hustleranomalies@gmail.com"

BRANCH = "main"

# =====================

def run(cmd):
    print(f"\n> {' '.join(cmd)}")
    r = subprocess.run(
        cmd,
        cwd=PROJECT,
        text=True,
        shell=True
    )

    if r.returncode != 0:
        raise RuntimeError(f"FAILED: {' '.join(cmd)}")


def git_exists():
    try:
        subprocess.run(
            ["git", "--version"],
            capture_output=True,
            check=True
        )
        return True
    except:
        return False


def ensure_repo():

    if not Path(PROJECT).exists():
        raise FileNotFoundError(PROJECT)

    if not Path(PROJECT, ".git").exists():
        run(["git", "init"])


def ensure_remote():

    remotes = subprocess.run(
        ["git", "remote"],
        cwd=PROJECT,
        capture_output=True,
        text=True
    ).stdout

    if "origin" in remotes:
        run(["git", "remote", "remove", "origin"])

    run([
        "git",
        "remote",
        "add",
        "origin",
        REMOTE
    ])


def commit():

    run(["git", "config", "user.name", GIT_NAME])

    run([
        "git",
        "config",
        "user.email",
        GIT_EMAIL
    ])

    run(["git", "add", "."])

    subprocess.run(
        [
            "git",
            "commit",
            "-m",
            "Auto upload"
        ],
        cwd=PROJECT
    )


def push():

    try:
        run([
            "git",
            "branch",
            "-M",
            BRANCH
        ])
    except:
        pass

    run([
        "git",
        "push",
        "-u",
        "origin",
        BRANCH
    ])


def main():

    print("\n🚀 Uploading Da RoastBox\n")

    if not git_exists():
        print("Git not installed.")
        sys.exit()

    ensure_repo()

    ensure_remote()

    commit()

    push()

    print("\n✅ Upload complete")


if __name__ == "__main__":
    try:
        main()

    except Exception as e:
        print(f"\n❌ {e}")

        input("\nPress Enter...")