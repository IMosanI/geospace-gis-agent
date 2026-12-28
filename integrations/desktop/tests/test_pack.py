"""Thin adapter preview packaging checks without licensed desktop runtimes."""
import hashlib
import json
import subprocess
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path

PACK=Path(__file__).resolve().parents[1]/'pack.py'


class AdapterPackTests(unittest.TestCase):
    def test_fresh_thin_packages_and_exact_receipts(self):
        with tempfile.TemporaryDirectory() as tmp:
            output=Path(tmp)
            proc=subprocess.run([sys.executable,str(PACK),'--output',str(output)],capture_output=True,text=True)
            self.assertEqual(proc.returncode,0,proc.stderr)
            qgis=output/'geospace-qgis-0.2.2.zip'
            pro=output/'geospace-arcgis-pro-0.2.2.zip'
            self.assertEqual(sorted(p.name for p in output.glob('*.zip')),sorted([qgis.name,pro.name]))
            self.assertEqual(list(output.glob('*.esriAddinX')),[])
            for f in (qgis,pro):
                receipt=json.loads((output/(f.name+'.json')).read_text(encoding='utf-8'))
                self.assertEqual(receipt['sha256'],hashlib.sha256(f.read_bytes()).hexdigest())
                self.assertEqual(receipt['bytes'],f.stat().st_size)
                self.assertFalse(receipt['native_verified'])
                with zipfile.ZipFile(f) as archive:
                    self.assertIsNone(archive.testzip())
                    self.assertFalse(any(n.endswith(('.dll','.exe','.pyc')) for n in archive.namelist()))
                    self.assertTrue(any(n.endswith('/geospace_desktop/client.py') for n in archive.namelist()))
            with zipfile.ZipFile(qgis) as a:
                self.assertIn('geospace/processing_provider.py',a.namelist())
                self.assertIn('version=0.2.2',a.read('geospace/metadata.txt').decode())
            with zipfile.ZipFile(pro) as a:
                self.assertIn('geospace-pro/GeoSpace.pyt',a.namelist())
                self.assertIn('geospace-pro/addin-source/AssistantView.xaml',a.namelist())
                self.assertIn('geospace-pro/addin-source/GeoSpace.Pro.csproj',a.namelist())
            original=qgis.read_bytes()
            retry=subprocess.run([sys.executable,str(PACK),'--output',str(output)],capture_output=True,text=True)
            self.assertNotEqual(retry.returncode,0)
            self.assertEqual(original,qgis.read_bytes())


if __name__=='__main__':unittest.main()
