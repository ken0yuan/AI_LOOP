"""Real inventory resolution, retained HTML, retry and version-isolation checks."""
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
import api_task_docs as docs
import prepare_adapt_information as prepare
from test_extract_docs_inventory import inventory


class ApiTaskDocsTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.run = Path(temporary.name)
        self.calls = []
        self.rows = [('torch.add', 'py:function', 'generated/torch.add.html#$'),
                     ('torch.Tensor.add', 'py:method', 'generated/torch.Tensor.add.html#$'),
                     ('torch.alias', 'py:function', 'generated/torch.add.html#torch.add')]

    def fetch(self, url):
        self.calls.append(url)
        data = inventory(self.rows) if url.endswith('/objects.inv') else b'<!doctype html><html><body>API reference</body></html>'
        return data, url

    def download(self, apis=None, version='main', fetch=None):
        return docs.download_api_docs(self.run, apis or {'torch.add':'torch.add'}, version, fetch=fetch or self.fetch)

    def test_html_and_exact_declaration_metadata_stay_in_run(self):
        result = self.download({'Tensor.add':'Tensor.add'}, '2.15')
        self.assertEqual(list(result), ['Tensor.add'])
        self.assertTrue(result['Tensor.add'].startswith('api-docs/2.15/'))
        self.assertIn(b'API reference', (self.run/result['Tensor.add']).read_bytes())
        manifest = json.loads((self.run/'api-docs/2.15/manifest.json').read_text(encoding='utf-8'))
        row = manifest['apis']['Tensor.add']
        self.assertEqual(row['inventory_api'], 'torch.Tensor.add')
        self.assertEqual(row['url'], 'https://docs.pytorch.org/docs/2.15/generated/torch.Tensor.add.html#torch.Tensor.add')
        self.assertEqual(row['sha256'], docs.digest((self.run/result['Tensor.add']).read_bytes()))

    def test_verified_alias_task_uses_representative_page(self):
        result = self.download({'torch.old_task':'torch.add'})
        self.assertEqual(list(result), ['torch.old_task'])
        self.assertTrue(self.calls[-1].endswith('/generated/torch.add.html'))

    def test_same_page_is_downloaded_once_for_multiple_document_names(self):
        result = self.download({'torch.add':'torch.add','torch.alias':'torch.alias'})
        self.assertEqual(result['torch.add'], result['torch.alias'])
        self.assertEqual(len(self.calls), 2)

    def test_same_run_can_resume_without_network(self):
        first = self.download()
        self.assertEqual(self.download(fetch=lambda url: self.fail('unexpected request '+url)), first)

    def test_tampered_html_is_downloaded_again(self):
        result = self.download()
        (self.run/result['torch.add']).write_bytes(b'broken')
        self.calls.clear()
        self.download()
        self.assertEqual(len(self.calls), 1)
        self.assertIn(b'<html>', (self.run/result['torch.add']).read_bytes())

    def test_fixed_version_never_uses_main_even_if_it_is_cached(self):
        self.download()
        self.calls.clear()
        fixed = self.download(version='2.15')
        self.assertTrue(all('/docs/2.15/' in u for u in self.calls))
        self.assertTrue(fixed['torch.add'].startswith('api-docs/2.15/'))

    def test_missing_inventory_entry_is_not_guessed_or_replaced_by_other_version(self):
        with self.assertRaisesRegex(ValueError, 'no official declaration.*2.15'):
            self.download({'torch.unknown':'torch.unknown'}, '2.15')
        self.assertEqual(self.calls, ['https://docs.pytorch.org/docs/2.15/objects.inv'])

    def test_wrong_version_redirect_and_non_html_are_rejected(self):
        for mode in ['redirect','nonhtml']:
            with self.subTest(mode=mode), tempfile.TemporaryDirectory() as temp:
                def fetch(url):
                    if url.endswith('/objects.inv'):return self.fetch(url)
                    return (b'{}',url) if mode=='nonhtml' else (b'<html></html>',url.replace('/2.15/','/main/'))
                with self.assertRaisesRegex(ValueError, 'not HTML|outside PyTorch'):
                    docs.download_api_docs(temp, {'torch.add':'torch.add'}, '2.15', fetch=fetch)

    def test_inventory_redirect_to_latest_is_rejected(self):
        with self.assertRaisesRegex(ValueError, 'changed version'):
            self.download(version='2.15', fetch=lambda url: (inventory(self.rows), url.replace('/2.15/','/main/')))

    def test_partial_downloads_remain_for_retry(self):
        def fetch(url):
            if 'torch.Tensor.add.html' in url:raise OSError('temporary outage')
            return self.fetch(url)
        with self.assertRaisesRegex(ValueError, 'torch.Tensor.add.*temporary outage'):
            self.download({'torch.add':'torch.add','torch.Tensor.add':'torch.Tensor.add'}, fetch=fetch)
        manifest = json.loads((self.run/'api-docs/main/manifest.json').read_text(encoding='utf-8'))
        self.assertTrue((self.run/manifest['apis']['torch.add']['path']).is_file())
        self.calls.clear()
        self.download({'torch.add':'torch.add','torch.Tensor.add':'torch.Tensor.add'})
        self.assertEqual(len(self.calls), 1)

    def test_existing_task_file_survives_document_download_failure(self):
        from test_prepare_adapt_information import AdaptInformationTests
        fixture = AdaptInformationTests('test_all_no_stops_without_creating_output')
        fixture.setUp()
        try:
            fixture.description('API `Tensor.add` needs adaptation')
            fixture.output.write_text('{"task-branches":["adapt-old"],"other":"keep"}', encoding='utf-8')
            before = fixture.output.read_bytes()
            with patch.object(prepare, 'download_api_docs', side_effect=ValueError('API document missing')):
                with self.assertRaisesRegex(ValueError, 'API document missing'):
                    prepare.prepare(fixture.basic, root=fixture.root)
            self.assertEqual(fixture.output.read_bytes(), before)
        finally:
            fixture.doCleanups()

    def test_fixed_preparation_uses_selected_table_version_and_real_downloader(self):
        from test_prepare_adapt_information import AdaptInformationTests
        fixture = AdaptInformationTests('test_all_no_stops_without_creating_output')
        fixture.setUp()
        try:
            with fixture.connection() as c:
                c.execute('CREATE TABLE "API支持数据_2.15" AS SELECT * FROM "API支持数据"')
            fixture.description('API `Tensor.add` needs adaptation', 'data/venv/torch-2.15.1/python-3.11.17',
                                torch_npu_version='2.17.0dev', pytorch_version='2.15.1+cpu')
            with patch.object(prepare, 'download_api_docs', wraps=docs.download_api_docs), \
                    patch.object(docs, 'fetch_url', side_effect=self.fetch):
                result = prepare.prepare(fixture.basic, root=fixture.root)
            self.assertEqual(result['status'], 'ADAPT_INFORMATION_READY')
            mapping = json.loads(fixture.output.read_text(encoding='utf-8'))['api-docs']
            self.assertEqual(list(mapping), ['Tensor.add'])
            self.assertTrue((fixture.task/mapping['Tensor.add']).is_file())
            self.assertTrue(all('/docs/2.15/' in u for u in self.calls))
        finally:
            fixture.doCleanups()

    def test_no_tasks_clear_mapping_but_keep_previously_downloaded_html(self):
        from test_prepare_adapt_information import AdaptInformationTests
        fixture = AdaptInformationTests('test_all_no_stops_without_creating_output')
        fixture.setUp()
        try:
            fixture.description('API `Tensor.add` needs adaptation')
            prepare.prepare(fixture.basic, root=fixture.root)
            mapping = json.loads(fixture.output.read_text(encoding='utf-8'))['api-docs']
            fixture.description('API `torch.already_done` needs adaptation')
            with patch.object(prepare, 'download_api_docs') as downloader:
                self.assertEqual(prepare.prepare(fixture.basic, root=fixture.root)['status'], 'NO_ADAPTATION_REQUIRED')
                downloader.assert_not_called()
            self.assertNotIn('api-docs', json.loads(fixture.output.read_text(encoding='utf-8')))
            self.assertTrue(all((fixture.task/path).is_file() for path in mapping.values()))
        finally:
            fixture.doCleanups()


if __name__ == '__main__':
    unittest.main()
