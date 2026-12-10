"""Versioned ownership57 admission using the shared responsibility engine.

Prior control records retain their authenticated producer bytes. Ownership
changes only the fixed cohort and pins this extension and its shared engine.
"""
import argparse
import json
from pathlib import Path

from phase_responsibility_coverage import ResponsibilityCoverage, MODEL
from phase_responsibility_coverage import validate_canonical as validate_shared
from verification_observations import require

ROOT = Path(__file__).resolve().parent.parent


def require_extension(contract, extension):
    require(contract.get('phase') == 'ownership'
            and contract.get('phaseExtension') == extension,
            'OWNERSHIP_COVERAGE_EXTENSION_CHANGED')


class OwnershipCoverage(ResponsibilityCoverage):
    phase_counts = {'ownership': (57, 31)}
    engine_path = Path(__file__)

    def __init__(self, root, contract):
        super().__init__(root, contract)
        require_extension(self.contract, self.reference(self.engine_path))
        core = self.contract['sharedEngine']
        require(core['path'] == 'scripts/phase_responsibility_coverage.py',
                'OWNERSHIP_COVERAGE_SHARED_ENGINE_CHANGED')
        require(self.hashes.hash(self.local(core['path'])) == core['sha256'].upper(),
                'OWNERSHIP_COVERAGE_SHARED_ENGINE_CHANGED')


def validate_canonical(root, inventory):
    return validate_shared(root, inventory, coverage_type=OwnershipCoverage)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--contract', type=Path, required=True)
    parser.add_argument('--assemble', action='store_true')
    args = parser.parse_args()
    coverage = OwnershipCoverage(ROOT, args.contract)
    print(json.dumps(coverage.assemble() if args.assemble
                     else validate_canonical(ROOT, coverage.contract['inventory'])))
