# Permite `import app` / `import eva` al correr pytest desde la raiz
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
