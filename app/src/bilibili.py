import requests
from bilibili_api import HEADERS, video, sync


class BilibiliVideo:
    def __init__(self, bvid):
        self.bvid = bvid
        self._pages = None

    def _ensure_pages(self):
        if self._pages is None:
            attr = video.Video(bvid=self.bvid)
            self._pages = sync(attr.get_pages())
        return self._pages

    def get_pages_count(self):
        return len(self._ensure_pages())

    @staticmethod
    def get_bytes_by_url(url):
        response = requests.get(url, headers=HEADERS)
        return response.content

    def get_audio_url(self, page=0):
        pages = self._ensure_pages()
        cid = pages[page]['cid']
        attr = video.Video(bvid=self.bvid)
        video_download_data = video.VideoDownloadURLDataDetecter(
            sync(attr.get_download_url(cid=cid))
        ).detect_best_streams()
        audio_stream = None
        for download_url in video_download_data:
            if isinstance(download_url, video.AudioStreamDownloadURL):
                audio_stream = download_url
                break
        return audio_stream.url