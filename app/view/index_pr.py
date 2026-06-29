#!/usr/bin/python3
# _*_ coding: utf-8 _*_
#
# Copyright (C) 2026 - 2026 yundem, Inc. All Rights Reserved 
#
# @Time    : 2026/6/16 13:52
# @Author  : yundem
# @File    : index_pr.py
# @IDE     : PyCharm
import json
import os
import threading

from PySide2.QtCore import QObject, Signal
from bilibili_api import search, sync
from app.paths import resource_path


class IndexPresenter(QObject):
    search_signal = Signal(dict)
    """格式约定 {'state': bool, 'data': list, 'total': int}"""
    audio_url_signal = Signal(dict)
    """格式约定 {'state': bool, 'path': str, 'bvid': str, 'page': int, 'total_pages': int}"""
    download_signal = Signal(dict)
    """格式约定 {'state': bool, 'bvid': str}"""

    def __init__(self):
        super().__init__()
        self._pending_bvid = None


    def toggle_favorite(self, item: dict) -> bool:
        favs = _load_favorites_raw()
        for i, f in enumerate(favs):
            if f['bvid'] == item['bvid']:
                favs.pop(i)
                _save_favorites_raw(favs)
                return False
        favs.append(item)
        _save_favorites_raw(favs)
        return True


    def is_favorite(self, bvid: str) -> bool:
        return any(f['bvid'] == bvid for f in _load_favorites_raw())


    def get_favorites(self) -> list:
        return _load_favorites_raw()


    def search_music(self, keyword: str, page: int = 1, page_size: int = 10):
        threading.Thread(target=self._do_search, args=(keyword, page, page_size), daemon=True).start()


    def _do_search(self, keyword, page, page_size):
        try:
            response = sync(search.search_by_type(
                keyword, search_type=search.SearchObjectType.VIDEO,
                page=page, page_size=page_size
            ))
            self.search_signal.emit({
                'state': True,
                'data': response['result'],
                'total': response.get('numResults', 0)
            })
        except Exception:
            self.search_signal.emit({'state': False, 'data': [], 'total': 0})


    def get_audio_url(self, bvid: str, page=0):
        self._pending_bvid = bvid
        threading.Thread(target=self._do_get_audio_url, args=(bvid, page), daemon=True).start()


    def _is_stale(self, bvid):
        return self._pending_bvid != bvid


    def _cleanup_temp(self, fd, path):
        try:
            os.close(fd)
        except OSError:
            pass
        try:
            os.remove(path)
        except OSError:
            pass


    def _do_get_audio_url(self, bvid, page=0):
        import os, tempfile
        import requests
        from app.src.bilibili import BilibiliVideo
        from bilibili_api import HEADERS
        fd = None
        path = None
        try:
            video = BilibiliVideo(bvid)
            total_pages = video.get_pages_count()
            url = video.get_audio_url(page=page)
            if self._is_stale(bvid):
                return
            resp = requests.get(url, headers=HEADERS, stream=True)
            if self._is_stale(bvid):
                return
            if resp.status_code != 200:
                self.audio_url_signal.emit({'state': False, 'path': '', 'bvid': bvid, 'page': page, 'total_pages': total_pages})
                return
            fd, path = tempfile.mkstemp(suffix='.m4a')
            for chunk in resp.iter_content(chunk_size=65536):
                if self._is_stale(bvid):
                    self._cleanup_temp(fd, path)
                    return
                os.write(fd, chunk)
            os.close(fd)
            if self._is_stale(bvid):
                os.remove(path)
                return
            self.audio_url_signal.emit({'state': True, 'path': path, 'bvid': bvid, 'page': page, 'total_pages': total_pages})
        except Exception:
            if fd is not None:
                self._cleanup_temp(fd, path)
            self.audio_url_signal.emit({'state': False, 'path': '', 'bvid': bvid, 'page': page, 'total_pages': 1})
        except Exception:
            if fd is not None:
                self._cleanup_temp(fd, path)
            self.audio_url_signal.emit({'state': False, 'path': '', 'bvid': bvid, 'page': page})


    def download_audio(self, bvid: str, save_path: str):
        threading.Thread(target=self._do_download_audio, args=(bvid, save_path), daemon=True).start()


    def _do_download_audio(self, bvid, save_path):
        try:
            from app.src.bilibili import BilibiliVideo
            video = BilibiliVideo(bvid)
            url = video.get_audio_url()
            data = video.get_bytes_by_url(url)
            with open(save_path, 'wb') as f:
                f.write(data)
            self.download_signal.emit({'state': True, 'bvid': bvid})
        except Exception:
            self.download_signal.emit({'state': False, 'bvid': bvid})


_FAVORITES_PATH = resource_path('favorites.json')


def _load_favorites_raw():
    try:
        with open(_FAVORITES_PATH, 'r', encoding='utf-8') as f:
            return json.load(f)
    except (FileNotFoundError, json.JSONDecodeError):
        return []


def _save_favorites_raw(favs):
    with open(_FAVORITES_PATH, 'w', encoding='utf-8') as f:
        json.dump(favs, f, ensure_ascii=False, indent=2)




if __name__ == '__main__':
    demo = IndexPresenter()
    demo.search_music('第一滴泪')

