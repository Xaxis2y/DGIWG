# SPDX-License-Identifier: GPL-2.0-or-later
# Copyright (c) 2026 Eui Soo SON
"""
DGIWG GeoPackage Compliance Validator v1.72.

Double-click this file, or run it from an activated dedicated Anaconda
environment with: python DGIWG_Validator_v1_72.py
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from dgiwg_validator.main import main

main()
