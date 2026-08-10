#!/bin/sh
set -eu
mkdir -p scratch
printf 'COMMAND_INJECTION_DEMO_ONLY\n' > scratch/injection-proof.txt
