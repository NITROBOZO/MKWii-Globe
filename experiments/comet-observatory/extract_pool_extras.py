"""Extract the extra carousel models from the owner's SMG1 and SMG2 discs."""
import argparse
from pathlib import Path
import subprocess
from pool_extras import entries


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--smg1', required=True, type=Path)
    parser.add_argument('--smg2', required=True, type=Path)
    parser.add_argument('--dolphin-tool', required=True, type=Path)
    parser.add_argument('--root', type=Path, default=Path(__file__).resolve().parents[2])
    args = parser.parse_args()
    catalogue = entries(args.root, validate=False)
    targets = sorted({entry.archive for entry in catalogue} |
                     {attachment.archive for entry in catalogue for attachment in entry.attachments})
    for target in targets:
        game = target.parents[3].name
        disc = args.smg1 if game == 'smg1' else args.smg2
        subprocess.run([str(args.dolphin_tool), 'extract', '-i', str(disc),
                        '-o', str(target.parents[3]), '-p', 'DATA',
                        '-s', 'ObjectData/' + target.name, '-q'], check=True)
        if not target.is_file():
            raise FileNotFoundError(target)
        print(game, target.name, flush=True)


if __name__ == '__main__':
    main()
