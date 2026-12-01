import os
import tempfile
import unittest
from unittest.mock import patch

import local_media


class LocalMediaFormatTests(unittest.TestCase):
    def test_scanner_includes_common_video_containers(self):
        names = ('film.mkv', 'camera.mts', 'disc.vob', 'clip.3g2', 'notes.txt')
        original_files = local_media.FILES.copy()
        try:
            with tempfile.TemporaryDirectory() as folder:
                for name in names:
                    with open(os.path.join(folder, name), 'wb'):
                        pass
                items, truncated = local_media.scan_folder(folder)
        finally:
            local_media.FILES.clear()
            local_media.FILES.update(original_files)

        self.assertFalse(truncated)
        self.assertEqual({item['filename'] for item in items}, set(names[:-1]))
        self.assertTrue(all(item['kind'] == 'video' for item in items))

    def test_mkv_uses_matroska_mime_and_transcode_fallback(self):
        self.assertEqual(local_media.MIME_MAP['.mkv'], 'video/x-matroska')
        with tempfile.NamedTemporaryFile(suffix='.mkv') as media_file:
            with patch.object(local_media, 'find_tool', return_value=None), \
                    patch.object(local_media, 'has_ffmpeg', return_value=False):
                info = local_media.probe(media_file.name)

        self.assertFalse(info['direct'])
        self.assertFalse(info['canTranscode'])

    def test_video_thumbnail_uses_fast_seek_and_reuses_cached_frame(self):
        original_files = local_media.FILES.copy()
        original_thumb_dir = local_media.THUMB_DIR
        try:
            with tempfile.TemporaryDirectory() as folder:
                media_path = os.path.join(folder, 'movie.mkv')
                with open(media_path, 'wb') as media_file:
                    media_file.write(b'mkv')
                local_media.FILES['thumbnail-test'] = media_path
                local_media.THUMB_DIR = os.path.join(folder, 'thumb-cache')

                def fake_ffmpeg(command, **_kwargs):
                    with open(command[-1], 'wb') as thumbnail_file:
                        thumbnail_file.write(b'\xff\xd8test\xff\xd9')

                with patch.object(local_media, 'find_tool', return_value='ffmpeg'), \
                        patch.object(local_media, 'probe', side_effect=AssertionError('probe should be skipped')), \
                        patch.object(local_media.subprocess, 'run', side_effect=fake_ffmpeg) as run:
                    first = local_media.thumbnail('thumbnail-test')
                    second = local_media.thumbnail('thumbnail-test')

                self.assertEqual(first, b'\xff\xd8test\xff\xd9')
                self.assertEqual(second, first)
                self.assertEqual(run.call_count, 1)
                self.assertEqual(run.call_args.args[0][run.call_args.args[0].index('-ss') + 1], '2.00')
        finally:
            local_media.THUMB_DIR = original_thumb_dir
            local_media.FILES.clear()
            local_media.FILES.update(original_files)


if __name__ == '__main__':
    unittest.main()
