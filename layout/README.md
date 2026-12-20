# layout

Physical verification (DRC/LVS) and its tooling. Where the artifacts land is decided by the flow this repo adopts.

## klt pin

`toolchain.json` pins the klayout-tools build this repo verifies against: a VCS URL at one commit plus the commands it must expose. `toolchain_pin.py` is the one shared check of that pin — the capability list, the recorded commit and the installed `klt version --format json` identity — that every DRC, extraction and LVS runner calls before doing anything:

```
python3 layout/toolchain_pin.py check          # exit 0 clean, 1 on a violation, 2 on usage
python3 layout/toolchain_pin.py install-spec   # the validated install URL, for CI
```
