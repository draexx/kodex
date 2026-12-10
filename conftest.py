# Permite `import app` / `import kodex` al correr pytest desde la raiz
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
