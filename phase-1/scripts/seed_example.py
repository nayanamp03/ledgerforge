"""Task 1 starter loader, kept so the Day-1 command still works:

    python -m scripts.seed_example

From Task 3 on it simply calls the real loader (scripts/seed.py). Run `alembic upgrade head` first.
"""
from scripts.seed import run


def main():
    return run()


if __name__ == "__main__":
    main()
