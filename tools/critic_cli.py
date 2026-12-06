"""Run Critic on an arbitrary claim case and its exact paper PDFs."""
import argparse
import asyncio
from pathlib import Path
from agents.critic import CriticAgent
from config.settings import Settings
from schemas.critic import CriticCase

def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--case', type=Path, required=True, help='One CriticCase JSON object')
    parser.add_argument('--pdf', action='append', required=True, metavar='PAPER_ID=PDF')
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    case = CriticCase.model_validate_json(args.case.read_text())
    paths = {}
    for assignment in args.pdf:
        paper_id, separator, path = assignment.partition('=')
        if not separator or not paper_id or not path or paper_id in paths:
            parser.error('Each --pdf must be a unique PAPER_ID=PDF mapping')
        paths[paper_id] = Path(path)
    result = asyncio.run(CriticAgent(Settings.from_env()).run(case, paths))
    with args.output.open('x') as file:
        file.write(result.model_dump_json(indent=2)+'\n')
    print(args.output)

if __name__ == '__main__':
    main()
