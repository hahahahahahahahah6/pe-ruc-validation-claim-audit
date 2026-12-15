import importlib.util
import json
import os
import re
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'src'))
from pe_ruc_validation_claim_audit.audit import audit, claims, evidence, prose
from pe_ruc_validation_claim_audit.phrases import RUCVALIDATION, NORUCVALIDATION, GENERIC_NAMES


class AuditTests(unittest.TestCase):
    def test_phrases(self):
        for items, count in ((RUCVALIDATION, 50), (NORUCVALIDATION, 24), (GENERIC_NAMES, 24)):
            self.assertEqual(len(items), count)
            self.assertEqual(len(set(items)), count)
        for phrase in NORUCVALIDATION:
            self.assertTrue(any(p in phrase for p in RUCVALIDATION), phrase)
            self.assertEqual(claims(phrase), (False, True))
        for phrase in RUCVALIDATION:
            self.assertEqual(claims(phrase), (True, False), phrase)
        self.assertEqual(claims('Does not validate ruc; verify ruc number.'), (True, True))
        self.assertEqual(claims(prose('```\nvalidate ruc\n```')), (False, False))

    def test_evidence(self):
        for source in ('import stdnum.pe.ruc\nstdnum.pe.ruc.validate(x)', 'from stdnum.pe import ruc as card\ncard.is_valid(x)', 'from stdnum.pe.ruc import validate as check\ncheck(x)', 'from custom import is_valid_ruc\nis_valid_ruc(x)', 'obj.check_peruvian_ruc(x)'):
            self.assertTrue(evidence(source), source)
        for source in ('from stdnum.pe.ruc import validate\nvalidate = other\nvalidate(x)', 'from stdnum.pe import ruc\nnit = other\nnit.validate(x)', 'def validate(x): pass\nvalidate(x)', 'broken !'):
            self.assertFalse(evidence(source), source)

    def test_findings_and_cli(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            (root / 'README.md').write_text('We validate ruc.\n')
            (root / 'tests').mkdir()
            (root / 'tests/test_sample.py').write_text('from stdnum.pe.ruc import validate\nvalidate(x)\n')
            self.assertEqual(audit(root)['findings'][0]['severity'], 'MEDIUM')
            cmd = [sys.executable, '-m', 'pe_ruc_validation_claim_audit', 'audit', temp]
            env = dict(os.environ, PYTHONPATH=str(ROOT / 'src'))
            def run(*args):
                return subprocess.run(cmd + list(args), env=env, text=True, capture_output=True)
            finding = 'documented-pe-ruc-validation-claim-false'
            self.assertEqual(run().returncode, 2)
            self.assertEqual(run('--fail-on', finding).returncode, 1)
            self.assertEqual(run('--ignore', finding).returncode, 0)
            self.assertEqual(json.loads(run('--json', '--verbose').stdout)['findings'][0]['id'], finding)
            (root / 'app.py').write_text('from stdnum.pe.ruc import is_valid\nis_valid(x)\n')
            (root / 'README.md').write_text('It does not validate ruc.\n')
            self.assertEqual(audit(root)['findings'][0]['id'], 'documented-no-pe-ruc-validation-claim-false')
            self.assertEqual(run().returncode, 2)
            self.assertEqual(run('--bad').returncode, 1)
            self.assertEqual(run(str(root / 'missing')).returncode, 1)

    def test_self_audit_and_text(self):
        self.assertFalse(audit(ROOT)['findings'])
        self.assertEqual(claims(prose((ROOT / 'README.md').read_text())), (False, False))
        for path in ROOT.rglob('*'):
            if path.is_file() and '__pycache__' not in path.parts and path.suffix != '.pyc' and 'dist' not in path.parts:
                text = path.read_text(errors='ignore').lower()
                for banned in ('portu' + 'guese', 'pt' + '-' + 'n' + 'if', 'pt' + '_' + 'n' + 'if', 'n' + 'if'):
                    self.assertIsNone(re.search(r'(?<![a-z])' + banned + r'(?![a-z])', text), str(path))

    def test_version(self):
        env = dict(os.environ, PYTHONPATH=str(ROOT / 'src'))
        result = subprocess.run([sys.executable, '-m', 'pe_ruc_validation_claim_audit', '--version'], env=env, text=True, capture_output=True)
        self.assertEqual((result.returncode, result.stdout.strip()), (0, '0.1.0'))


@unittest.skipUnless(importlib.util.find_spec('stdnum'), 'python-stdnum not installed')
class LiveFacts(unittest.TestCase):
    def test_ruc(self):
        from stdnum.pe import ruc
        from stdnum.exceptions import InvalidFormat, InvalidLength, InvalidComponent, InvalidChecksum
        for name in ('validate', 'is_valid', 'compact', 'clean', 'calc_check_digit', 'to_dni'):
            self.assertTrue(callable(getattr(ruc, name)), name)
        for name in ('format', 'split', 'mask', 'info', 'checksum', 'calc_check_digits', 'get_type'):
            self.assertFalse(hasattr(ruc, name), name)
        for value in ('20512333797', '10054148289', '10000000006', '15000000008', '17000000001', '20000000001'):
            self.assertEqual(ruc.validate(value), value)
            self.assertTrue(ruc.is_valid(value))
        self.assertEqual(ruc.compact('20512 333797'), '20512333797')
        self.assertEqual(ruc.validate('20512 333797'), '20512333797')
        cases = ((InvalidLength, ('', '2051233379', '205123337970', '20512-333797', '20512.333797')),
                 (InvalidFormat, ('2051233379a',)),
                 (InvalidComponent, ('30000000000', '00000000000')),
                 (InvalidChecksum, ('20512333798',)))
        for exception, values in cases:
            for value in values:
                with self.subTest(value=value), self.assertRaises(exception):
                    ruc.validate(value)
        weights = (5, 4, 3, 2, 7, 6, 5, 4, 3, 2)
        for base, check in (('2051233379', '7'), ('1005414828', '9'), ('0000000000', '1'), ('', '1')):
            self.assertEqual(ruc.calc_check_digit(base), check)
            weighted = sum(int(digit) * weight for digit, weight in zip(base, weights))
            self.assertEqual(int(check), (11 - weighted % 11) % 10)
        self.assertEqual(ruc.to_dni('10054148289'), '05414828')
        with self.assertRaises(InvalidComponent):
            ruc.to_dni('20512333797')
        self.assertEqual(ruc.clean('２０５１２３３３７９７'), '20512333797')
        self.assertEqual(ruc.validate('２０５１２３３３７９７'), '20512333797')

if __name__ == '__main__':
    unittest.main()
