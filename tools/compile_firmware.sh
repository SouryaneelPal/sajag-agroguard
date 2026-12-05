#!/usr/bin/env bash
# Compiles every Arduino / ESP32 sketch in the repo with arduino-cli.
# Used by GitHub Actions (CI and releases), and you can run it on your laptop too:
#
#     bash tools/compile_firmware.sh                 # just check that everything compiles
#     bash tools/compile_firmware.sh build/firmware  # also keep the .hex / .bin files
#
# Needs arduino-cli with the arduino:avr and esp32:esp32 cores installed
# (see .github/actions/setup-arduino-cores/action.yml for the exact versions).

set -euo pipefail

REPOSITORY_FOLDER="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
OUTPUT_FOLDER="${1:-}"

# One line per sketch: "<board FQBN> <sketch folder>". Add new sketches here.
SKETCHES_TO_COMPILE=(
    "arduino:avr:uno arduino_uno/water_sensor_bridge"
    "esp32:esp32:esp32 esp32_crawler/blink_test"
    "esp32:esp32:esp32 esp32_crawler/motor_control"
)

for sketch_entry in "${SKETCHES_TO_COMPILE[@]}"; do
    read -r board_fqbn sketch_folder <<< "${sketch_entry}"
    sketch_name="$(basename "${sketch_folder}")"
    echo "==> Compiling ${sketch_folder} for ${board_fqbn}"

    compile_arguments=(compile --fqbn "${board_fqbn}" --warnings default)
    if [[ -n "${OUTPUT_FOLDER}" ]]; then
        compile_arguments+=(--output-dir "${OUTPUT_FOLDER}/${sketch_name}")
    fi
    arduino-cli "${compile_arguments[@]}" "${REPOSITORY_FOLDER}/${sketch_folder}"
done

echo "All ${#SKETCHES_TO_COMPILE[@]} sketches compiled."
