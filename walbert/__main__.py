#!/usr/bin/env python3
"""Entry point for `python -m walbert`."""
import sys
import os

# Ensure the project root is on sys.path
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from main import main

main()
