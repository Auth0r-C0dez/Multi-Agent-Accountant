import argparse
from pathlib import Path
import sys
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"src"))
from app.simulation.scenario import replay_all, replay_latest

if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    group=parser.add_mutually_exclusive_group()
    group.add_argument("--latest",action="store_true")
    group.add_argument("--all",action="store_true")
    args=parser.parse_args()
    print(replay_all() if args.all else replay_latest())
