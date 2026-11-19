"""Cantatio live and file score following."""
import multiprocessing
import tkinter as tk
from matching_ui import MatchWorkspace


def main():
    from startup import launch
    def build(root):
        root.title("Cantatio | Match workspace")
        root.geometry("1100x760")
        root.minsize(820, 600)
        workspace = MatchWorkspace(root)
        workspace.pack(fill="both", expand=True)
        return workspace
    launch(build)


if __name__ == "__main__":
    multiprocessing.freeze_support()
    main()
