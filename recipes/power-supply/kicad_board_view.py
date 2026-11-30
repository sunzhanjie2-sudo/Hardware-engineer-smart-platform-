"""Export the native footprint rectangles and board bounds for a top-view report."""
import argparse
from hashlib import file_digest
import json
from pathlib import Path

import pcbnew


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('board',type=Path)
    parser.add_argument('output',type=Path)
    args = parser.parse_args()
    with args.board.open('rb') as stream:
        board_sha = file_digest(stream,'sha256').hexdigest()
    board = pcbnew.LoadBoard(str(args.board))
    outline = board.GetBoardEdgesBoundingBox()
    def bounds(rect):
        return [pcbnew.ToMM(n) for n in (rect.GetX(),rect.GetY(),rect.GetRight(),rect.GetBottom())]
    footprints = {part.GetReference():dict(at_mm=[pcbnew.ToMM(n) for n in (part.GetPosition().x,part.GetPosition().y)],
                  bounds_mm=bounds(part.GetBoundingBox(False,False))) for part in board.GetFootprints()}
    payload = dict(board_sha256=board_sha,bounds_mm=bounds(outline),footprints=footprints)
    args.output.write_text(json.dumps(payload,ensure_ascii=False,indent=2),encoding='utf-8')


if __name__=='__main__':
    main()
