"""stands in for the program that starts the next run: one request to the made-up gh"""
import os, subprocess, sys
how, name, *command = sys.argv[1:]; print("theorem secret_text:", how, name, flush=True)
sys.exit(subprocess.run(["gh", "workflow", "run", "klaus.yml", "-R", os.environ["GITHUB_REPOSITORY"], "-f", "piece=" + name, "-f", "command=" + " ".join(command)]).returncode)
