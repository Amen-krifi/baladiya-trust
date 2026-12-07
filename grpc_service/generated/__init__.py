import os
import sys

# Generated modules import each other by plain name, so expose this folder.
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
