import json
import os
import re
import sys
import webbrowser
from datetime import datetime

import pyglet
from PySide2.QtCore import Qt, QTimer, QSettings
from PySide2.QtGui import QIcon
from PySide2.QtWidgets import QWidget, QVBoxLayout, QHBoxLayout, QApplication, QTableWidgetItem, QFileDialog, QFrame, \
    QSystemTrayIcon
from xsideui import XWidget, XPushButton, IconName, XButtonVariant, XSize, XSlider, XColor, XImage, XTableWidget, \
    XLineEdit, XLabel, XNotif, XLoadingMask, XMenu, XPagination, XTabWidget, XDivider

from app.paths import resource_path
from app.view.index_pr import IndexPresenter

_DOWNLOAD_HISTORY_PATH = resource_path('download_history.json')

def _load_download_history():
    try:
        with open(_DOWNLOAD_HISTORY_PATH, 'r', encoding='utf-8') as f:
            return json.load(f)
    except (FileNotFoundError, json.JSONDecodeError):
        return []

def _save_download_history(items):
    with open(_DOWNLOAD_HISTORY_PATH, 'w', encoding='utf-8') as f:
        json.dump(items, f, ensure_ascii=False, indent=2)

def _add_download_history(item):
    items = _load_download_history()
    items.insert(0, item)
    _save_download_history(items)


_PLAYLIST_PATH = resource_path('playlist.json')
MAX_PLAYLIST_SIZE = 100

def _load_playlist():
    try:
        with open(_PLAYLIST_PATH, 'r', encoding='utf-8') as f:
            return json.load(f)
    except (FileNotFoundError, json.JSONDecodeError):
        return []

def _save_playlist(items):
    with open(_PLAYLIST_PATH, 'w', encoding='utf-8') as f:
        json.dump(items, f, ensure_ascii=False, indent=2)


class BiMusicWidget(XWidget):
    def __init__(self, parent=None):
        super(BiMusicWidget, self).__init__(parent)
        self.loading = None
        self._keyword = ''
        self._current_data = None
        self._seeking = False
        self._sidebar_visible = False
        self._last_download_data = None
        self._playlist = _load_playlist()
        self._playlist_index = -1
        self._play_loading = None
        self._volume_before_mute = 80
        self._transitioning = False
        self._scroll_text = ''
        self._scroll_offset = 0
        self._scroll_timer = QTimer(self)
        self._scroll_timer.timeout.connect(self._scroll_tick)
        self._progress_timer = QTimer(self)
        self._progress_timer.timeout.connect(self._update_progress)
        self.presenter = IndexPresenter()
        self.presenter.search_signal.connect(self.update_table)
        self.presenter.audio_url_signal.connect(self.play_audio)
        self.presenter.download_signal.connect(self._on_download_complete)
        self._init_ui()
        self._init_signal()
        self._init_tray()

    def _init_signal(self):
        # -- 播放控制 --
        self.play_btn.clicked.connect(self._toggle_play)
        self.last_btn.clicked.connect(self._prev_song)
        self.next_btn.clicked.connect(self._next_song)
        self.progress.sliderPressed.connect(lambda: setattr(self, '_seeking', True))
        self.progress.sliderReleased.connect(self._seek)

        # -- 搜索 --
        self.input.returnPressed.connect(self.search_music)

        # -- 操作按钮 --
        self.volume_btn.clicked.connect(self._show_volume_popup)
        self.volume_slider.valueChanged.connect(self._set_volume)
        self.fav_btn.clicked.connect(self._favorite_current_song)
        self.dl_btn.clicked.connect(self._download_current_song)

        # -- 侧面板切换 --
        self.toggle_panel_btn.clicked.connect(self._toggle_side_panel)

        # -- XTab 切换时刷新内容 --
        self.xtab.currentChanged.connect(self._on_tab_changed)

    def keyPressEvent(self, event):
        if event.key() == Qt.Key_Space and not self.input.hasFocus():
            self._toggle_play()
            return
        if event.key() == Qt.Key_Up:
            self._prev_song()
            return
        if event.key() == Qt.Key_Down:
            self._next_song()
            return
        super().keyPressEvent(event)

    def _init_tray(self):
        self.tray_icon = QSystemTrayIcon(QIcon(resource_path('logo.png')), self)
        tray_menu = XMenu()
        tray_menu.add_action('显示', triggered=self.show)
        tray_menu.add_action('退出', triggered=QApplication.quit)
        self.tray_icon.setContextMenu(tray_menu)
        self.tray_icon.activated.connect(self._on_tray_activated)
        self.tray_icon.show()

    def _on_tray_activated(self, reason):
        if reason == QSystemTrayIcon.DoubleClick:
            self.show()
            self.raise_()

    def closeEvent(self, event):
        event.ignore()
        self.hide()

    def search_music(self):
        keyword = self.input.text().strip()
        if not keyword:
            XNotif.error('搜索为空')
            return
        # 展开侧面板并切换到搜索标签
        if not self._sidebar_visible:
            self._toggle_side_panel()
        self.xtab.setCurrentIndex(0)
        if self.loading:
            self.loading.hide()
        self.search_pagination.show()
        self._keyword = keyword
        self.search_pagination.go_to_first_page()
        self.loading = XLoadingMask.show_loading(self.search_page, text='搜索中...')
        self.presenter.search_music(keyword, page=1, page_size=10)

    def update_table(self, data):
        if self.loading:
            self.loading.hide()
            self.loading = None
        if not data.get('state'):
            XNotif.error('搜索异常')
            return
        self.search_table.setRowCount(0)
        self.search_pagination.show()
        self.search_pagination.set_total(data['total'])
        for item in data['data']:
            row = self.search_table.rowCount()
            self.search_table.setRowCount(row + 1)
            clean_title = re.sub(r'<[^>]+>', '', item['title'])
            title_item = QTableWidgetItem(clean_title)
            title_item.setData(Qt.UserRole, {'bvid': item['bvid'], 'videos': item.get('videos', 1)})
            self.search_table.setItem(row, 0, title_item)
            self.search_table.setItem(row, 1, QTableWidgetItem(item['duration']))
        if self.search_table.rowCount() == 0:
            self.search_table.setRowCount(1)
            self.search_table.setItem(0, 0, QTableWidgetItem('暂无内容'))

    def _show_context_menu(self, pos, table):
        item = table.itemAt(pos)
        if not item:
            return
        title_item = table.item(item.row(), 0)
        duration_item = table.item(item.row(), 1)
        data = title_item.data(Qt.UserRole)
        if not data:
            return
        data['title'] = title_item.text()
        data['duration'] = duration_item.text() if duration_item else ''
        menu = XMenu(table)
        if table == self.playlist_table:
            menu.add_action("播放", triggered=lambda: self.play_music(data))
            menu.add_action("从播放列表删除", triggered=lambda: self._remove_from_playlist(item.row()))
            menu.add_action("清除全部", triggered=self._clear_playlist)
        elif table == self.dl_table:
            dl_path = data.get('path', '')
            menu.add_action("播放", triggered=lambda: self._play_local_file(dl_path, data.get('title', '')))
            menu.add_action("删除", triggered=lambda: self._delete_download(data, item.row()))
            menu.add_action("打开目录", triggered=lambda: self._open_download_dir(dl_path))
        elif table == self.fav_table:
            menu.add_action("播放", triggered=lambda: self.play_music(data))
            menu.add_action("下载", triggered=lambda: self.download_music(data))
            menu.add_action("取消收藏", triggered=lambda: self.favorite_music(data))
            menu.add_action("播放全部", triggered=self._play_all_favorites)
        else:
            fav_text = "取消收藏" if self.presenter.is_favorite(data['bvid']) else "收藏"
            menu.add_action("播放", triggered=lambda: self.play_music(data))
            menu.add_action("下载", triggered=lambda: self.download_music(data))
            menu.add_action(fav_text, triggered=lambda: self.favorite_music(data))
        menu.exec_(table.viewport().mapToGlobal(pos))

    def _set_song_name(self, text):
        self._scroll_text = text
        self._scroll_offset = 0
        self._scroll_timer.stop()
        fm = self.song_name.fontMetrics()
        if fm.horizontalAdvance(text) > self.song_name.width():
            self.song_name.setAlignment(Qt.AlignLeft | Qt.AlignVCenter)
            self._scroll_timer.start(200)
        else:
            self.song_name.setText(text)
            self.song_name.setAlignment(Qt.AlignCenter)

    def _scroll_tick(self):
        self._scroll_offset += 1
        if self._scroll_offset > len(self._scroll_text):
            self._scroll_offset = 0
        self.song_name.setText(self._scroll_text[self._scroll_offset:] + '   ' + self._scroll_text[:self._scroll_offset])

    def play_music(self, data):
        bvid = data['bvid']
        for i, item in enumerate(self._playlist):
            if item['bvid'] == bvid:
                del self._playlist[i]
                if self._playlist_index > i:
                    self._playlist_index -= 1
                elif self._playlist_index == i:
                    self._playlist_index = -1
                break
        self._playlist.append({'bvid': bvid, 'title': data.get('title', ''), 'duration': data.get('duration', ''), 'videos': data.get('videos', 1)})
        if len(self._playlist) > MAX_PLAYLIST_SIZE:
            self._playlist.pop(0)
            if self._playlist_index > 0:
                self._playlist_index -= 1
        self._playlist_index = len(self._playlist) - 1
        _save_playlist(self._playlist)
        self._refresh_playlist_table()
        self._play_internal(data, page=0, total_pages=data.get('videos', 1))

    def _play_internal(self, data, page=0, total_pages=1):
        if hasattr(self, '_audio_player') and self._audio_player:
            self._audio_player.pause()
            self._progress_timer.stop()
        self._current_data = data
        self._current_data['page'] = page
        self._current_data['total_pages'] = total_pages
        if data.get('title'):
            self._set_song_name(data['title'])
        self._play_loading = XLoadingMask.show_loading(self.player_panel, text='')
        self.presenter.get_audio_url(data['bvid'], page=page)

    def play_audio(self, data):
        if self._play_loading:
            self._play_loading.hide()
            self._play_loading = None
        if not data.get('state'):
            XNotif.error('获取音源失败')
            return
        if hasattr(self, '_audio_player') and self._audio_player:
            self._audio_player.delete()
        if hasattr(self, '_temp_path') and self._temp_path:
            try:
                os.remove(self._temp_path)
            except OSError:
                pass

        self._temp_path = data['path']
        self._audio_player = pyglet.media.Player()
        self._audio_player.volume = self.volume_slider.value() / 100.0  # 音量弹出面板中的滑块值
        self._transitioning = False
        source = pyglet.media.load(self._temp_path)
        self._audio_player.queue(source)
        self._audio_player.push_handlers(on_player_eos=self._on_song_end)
        self._audio_player.play()

        if self._current_data:
            page = data.get('page', 0)
            total = data.get('total_pages', 1)
            self._current_data['page'] = page
            self._current_data['total_pages'] = total
            title = self._current_data.get('title', '')
            if total > 1:
                title += f' (P{page+1}/{total})'
            self._set_song_name(title)
        self.play_btn.set_x_icon(IconName.PAUSE)

        duration = int(getattr(source, 'duration', 0))
        self.progress.setRange(0, duration if duration > 0 else 100)
        self.progress.setValue(0)
        self.time_total.setText(f'{duration//60:02d}:{duration%60:02d}')
        self.time_elapsed.setText('00:00')
        self._seeking = False
        self._progress_timer.start(500)
        self._highlight_playing_row()

    def _toggle_play(self):
        if not hasattr(self, '_audio_player') or not self._audio_player:
            return
        if self._audio_player.playing:
            self._audio_player.pause()
            self.play_btn.set_x_icon(IconName.PLAY)
            self._progress_timer.stop()
        else:
            self._audio_player.play()
            self.play_btn.set_x_icon(IconName.PAUSE)
            self._progress_timer.start(500)

    def _update_progress(self):
        if self._seeking or not hasattr(self, '_audio_player') or not self._audio_player:
            return
        current = int(self._audio_player.time)
        self.progress.setValue(current)
        self.time_elapsed.setText(f'{current//60:02d}:{current%60:02d}')
        if current >= self.progress.maximum() - 1 and not self._transitioning:
            self._transitioning = True
            self._progress_timer.stop()
            self.play_btn.set_x_icon(IconName.PLAY)
            self._play_next_in_playlist()

    def _on_song_end(self):
        if self._transitioning:
            return
        self._transitioning = True
        self._progress_timer.stop()
        self.play_btn.set_x_icon(IconName.PLAY)
        self._play_next_in_playlist()

    def _play_next_in_playlist(self):
        if self._current_data and self._current_data.get('page', 0) < self._current_data.get('total_pages', 1) - 1:
            next_page = self._current_data['page'] + 1
            self._play_page(next_page)
            return
        if self._playlist_index >= 0 and self._playlist_index < len(self._playlist) - 1:
            self._playlist_index += 1
            next_song = self._playlist[self._playlist_index]
            data = {'bvid': next_song['bvid'], 'title': next_song['title'], 'duration': next_song.get('duration', '')}
            if hasattr(self, '_temp_path') and self._temp_path:
                try:
                    os.remove(self._temp_path)
                except OSError:
                    pass
                self._temp_path = None
            self._play_internal(data, page=0, total_pages=next_song.get('videos', 1))
        else:
            favs = self.presenter.get_favorites()
            if favs:
                self._playlist.clear()
                for f in favs:
                    self._playlist.append({'bvid': f['bvid'], 'title': f.get('title', ''), 'duration': f.get('duration', '')})
                self._playlist_index = 0
                _save_playlist(self._playlist)
                self._refresh_playlist_table()
                if hasattr(self, '_temp_path') and self._temp_path:
                    try:
                        os.remove(self._temp_path)
                    except OSError:
                        pass
                    self._temp_path = None
                self._play_internal(self._playlist[0], page=0,
                                    total_pages=self._playlist[0].get('videos', 1))

    def _play_page(self, page):
        if not self._current_data:
            return
        if hasattr(self, '_temp_path') and self._temp_path:
            try:
                os.remove(self._temp_path)
            except OSError:
                pass
            self._temp_path = None
        self._play_internal(self._current_data, page=page,
                            total_pages=self._current_data.get('total_pages', 1))

    def _remove_from_playlist(self, row):
        if 0 <= row < len(self._playlist):
            del self._playlist[row]
            if self._playlist_index > row:
                self._playlist_index -= 1
            elif self._playlist_index == row:
                self._playlist_index = -1
            self._refresh_playlist_table()
            _save_playlist(self._playlist)

    def _clear_playlist(self):
        self._playlist.clear()
        self._playlist_index = -1
        _save_playlist(self._playlist)
        self._refresh_playlist_table()

    def _seek(self):
        self._seeking = False
        if hasattr(self, '_audio_player') and self._audio_player:
            self._audio_player.seek(self.progress.value())

    def _highlight_playing_row(self):
        if not self._current_data:
            return
        bvid = self._current_data.get('bvid')
        if not bvid:
            return
        for table in (self.search_table, self.fav_table, self.dl_table, self.playlist_table):
            for row in range(table.rowCount()):
                item = table.item(row, 0)
                if item and item.data(Qt.UserRole) and item.data(Qt.UserRole).get('bvid') == bvid:
                    table.setCurrentCell(row, 0)
                    table.selectRow(row)
                    break

    def _set_volume(self, val):
        if hasattr(self, '_audio_player') and self._audio_player:
            self._audio_player.volume = val / 100.0
        self.volume_btn.set_x_icon(IconName.VOLUME_MUTE if val == 0 else IconName.VOLUME_UP)

    def _show_volume_popup(self):
        # 将音量弹出面板定位在 volume_btn 正上方
        btn_global = self.volume_btn.mapToGlobal(self.volume_btn.rect().topLeft())
        popup_x = btn_global.x() - self.volume_popup.width() // 2 + self.volume_btn.width() // 2
        popup_y = btn_global.y() - self.volume_popup.height() - 6
        self.volume_popup.move(popup_x, popup_y)
        self.volume_popup.show()

    def _toggle_side_panel(self):
        # 切换侧面板显示/隐藏，同时调整窗口宽度
        if self._sidebar_visible:
            self.side_panel.hide()
            self.toggle_panel_btn.set_x_icon(IconName.RIGHT_DOUBLE)
            self.setMinimumWidth(320)
            self.resize(320, self.height())
            self._sidebar_visible = False
            self.divider.setVisible(False)
        else:
            self.side_panel.show()
            self.toggle_panel_btn.set_x_icon(IconName.LEFT_DOUBLE)
            panel_width = self.side_panel.minimumWidth() + 320 + 40
            self.setMinimumWidth(panel_width)
            self.resize(panel_width, self.height())
            self._sidebar_visible = True
            self.divider.setVisible(True)

    def _switch_to_tab(self, index):
        # 操作按钮（❤ ⬇）专用：展开侧面板 + 切换到指定标签
        if not self._sidebar_visible:
            self._toggle_side_panel()
        self.xtab.setCurrentIndex(index)

    def _on_tab_changed(self, index):
        # XTab 切换时刷新对应表格内容
        if index == 1:
            self._refresh_fav_table()
        elif index == 2:
            self._refresh_dl_table()
        elif index == 3:
            self._refresh_playlist_table()

    @property
    def _current_table(self):
        # 返回当前可见的表格
        return [self.search_table, self.fav_table, self.dl_table, self.playlist_table][self.xtab.currentIndex()]

    def _refresh_fav_table(self):
        self.fav_table.setRowCount(0)
        for item in self.presenter.get_favorites():
            row = self.fav_table.rowCount()
            self.fav_table.setRowCount(row + 1)
            ti = QTableWidgetItem(item['title'])
            ti.setData(Qt.UserRole, {'bvid': item['bvid'], 'videos': item.get('videos', 1)})
            self.fav_table.setItem(row, 0, ti)
            self.fav_table.setItem(row, 1, QTableWidgetItem(item.get('duration', '')))
        if self.fav_table.rowCount() == 0:
            self.fav_table.setRowCount(1)
            self.fav_table.setItem(0, 0, QTableWidgetItem('暂无收藏'))

    def _refresh_dl_table(self):
        self.dl_table.setRowCount(0)
        for item in _load_download_history():
            row = self.dl_table.rowCount()
            self.dl_table.setRowCount(row + 1)
            ti = QTableWidgetItem(item['title'])
            ti.setData(Qt.UserRole, {'bvid': item['bvid'], 'path': item.get('path', '')})
            self.dl_table.setItem(row, 0, ti)
            self.dl_table.setItem(row, 1, QTableWidgetItem(item.get('time', '')))
        if self.dl_table.rowCount() == 0:
            self.dl_table.setRowCount(1)
            self.dl_table.setItem(0, 0, QTableWidgetItem('暂无下载记录'))

    def _refresh_playlist_table(self):
        self.playlist_table.setRowCount(0)
        for item in self._playlist:
            row = self.playlist_table.rowCount()
            self.playlist_table.setRowCount(row + 1)
            ti = QTableWidgetItem(item['title'])
            ti.setData(Qt.UserRole, {'bvid': item['bvid'], 'videos': item.get('videos', 1)})
            self.playlist_table.setItem(row, 0, ti)
            self.playlist_table.setItem(row, 1, QTableWidgetItem(item.get('duration', '')))
        if self.playlist_table.rowCount() == 0:
            self.playlist_table.setRowCount(1)
            self.playlist_table.setItem(0, 0, QTableWidgetItem('播放列表为空'))

    def _prev_song(self):
        table = self._current_table
        row = table.currentRow()
        if row > 0:
            table.setCurrentCell(row - 1, 0)
        else:
            table.setCurrentCell(table.rowCount() - 1, 0)
        title_item = table.item(table.currentRow(), 0)
        if title_item:
            data = title_item.data(Qt.UserRole)
            if data:
                data['title'] = title_item.text()
                self.play_music(data)

    def _next_song(self):
        table = self._current_table
        row = table.currentRow()
        if row < table.rowCount() - 1:
            table.setCurrentCell(row + 1, 0)
        else:
            table.setCurrentCell(0, 0)
        title_item = table.item(table.currentRow(), 0)
        if title_item:
            data = title_item.data(Qt.UserRole)
            if data:
                data['title'] = title_item.text()
                self.play_music(data)

    def download_music(self, data):
        was_playing = False
        if hasattr(self, '_audio_player') and self._audio_player and self._audio_player.playing:
            was_playing = True
            self._audio_player.pause()

        settings = QSettings('BiMusic', 'BiMusic')
        last_dir = settings.value('download_dir', '')
        default_name = f"{data.get('title', 'audio')}.m4a"
        default_path = os.path.join(last_dir, default_name) if last_dir else default_name
        path, _ = QFileDialog.getSaveFileName(self, '保存音乐', default_path, '音频文件 (*.m4a)')
        if not path:
            if was_playing:
                self._audio_player.play()
            return
        settings.setValue('download_dir', os.path.dirname(path))
        if was_playing:
            self._audio_player.play()
        self._last_download_data = {'bvid': data['bvid'], 'title': data.get('title', ''), 'path': path}
        XNotif.success('开始下载...')
        self.presenter.download_audio(data['bvid'], path)

    def favorite_music(self, data):
        item = {'bvid': data['bvid'], 'title': data['title'], 'duration': data.get('duration', ''), 'videos': data.get('videos', 1)}
        if self.presenter.toggle_favorite(item):
            XNotif.success('已收藏')
        else:
            XNotif.success('已取消收藏')
        self._refresh_fav_table()

    def _favorite_current_song(self):
        if not self._current_data:
            XNotif.warning('当前没有播放的歌曲')
            return
        data = self._current_data.copy()
        self.favorite_music(data)

    def _play_all_favorites(self):
        favs = self.presenter.get_favorites()
        if not favs:
            XNotif.warning('收藏列表为空')
            return
        self._playlist.clear()
        for f in favs:
            self._playlist.append({'bvid': f['bvid'], 'title': f.get('title', ''), 'duration': f.get('duration', '')})
        self._playlist_index = 0
        _save_playlist(self._playlist)
        self._refresh_playlist_table()
        first = self._playlist[0]
        self._play_internal(first, page=0, total_pages=first.get('videos', 1))

    def _play_local_file(self, path, title):
        if not path or not os.path.exists(path):
            XNotif.error('文件不存在')
            return
        if hasattr(self, '_audio_player') and self._audio_player:
            self._audio_player.pause()
            self._progress_timer.stop()
        if hasattr(self, '_temp_path') and self._temp_path:
            try:
                os.remove(self._temp_path)
            except OSError:
                pass
        self._temp_path = path
        self._audio_player = pyglet.media.Player()
        self._audio_player.volume = self.volume_slider.value() / 100.0
        source = pyglet.media.load(path)
        self._audio_player.queue(source)
        self._audio_player.play()
        self._set_song_name(title)
        self.play_btn.set_x_icon(IconName.PAUSE)
        duration = int(getattr(source, 'duration', 0))
        self.progress.setRange(0, duration if duration > 0 else 100)
        self.progress.setValue(0)
        self.time_total.setText(f'{duration//60:02d}:{duration%60:02d}')
        self.time_elapsed.setText('00:00')
        self._seeking = False
        self._progress_timer.start(500)

    def _delete_download(self, data, row):
        path = data.get('path', '')
        if path and os.path.exists(path):
            try:
                os.remove(path)
            except OSError:
                pass
        items = _load_download_history()
        for i, item in enumerate(items):
            if item.get('bvid') == data.get('bvid'):
                items.pop(i)
                break
        _save_download_history(items)
        self._refresh_dl_table()
        XNotif.success('已删除')

    def _open_download_dir(self, path):
        if not path:
            return
        folder = os.path.dirname(path)
        if os.path.exists(folder):
            os.startfile(folder)

    def _download_current_song(self):
        if not self._current_data:
            XNotif.warning('当前没有播放的歌曲')
            return
        data = self._current_data.copy()
        self.download_music(data)

    def _on_download_complete(self, data):
        if data.get('state'):
            XNotif.success('下载完成')
            if self._last_download_data:
                _add_download_history({
                    'bvid': self._last_download_data['bvid'],
                    'title': self._last_download_data['title'],
                    'path': self._last_download_data['path'],
                    'time': datetime.now().strftime('%Y-%m-%d %H:%M')
                })
                self._last_download_data = None
        else:
            XNotif.error('下载失败')

    def _on_table_double_clicked(self, row, column, table):
        title_item = table.item(row, 0)
        if not title_item:
            return
        data = title_item.data(Qt.UserRole)
        if not data:
            return
        data['title'] = title_item.text()
        if table == self.dl_table:
            self._play_local_file(data.get('path', ''), data.get('title', ''))
        else:
            self.play_music(data)

    def on_page_changed(self, page):
        if self.loading:
            self.loading.hide()
        self.loading = XLoadingMask.show_loading(self.search_page, text='搜索中...')
        self.presenter.search_music(self._keyword, page=page, page_size=10)

    def _init_ui(self):
        # =====================  窗口基础  =====================
        self.hide_maximize_button()
        self.hide_minimize_button()
        self.set_title('BiMusic')
        self.set_logo(resource_path('logo.png'))
        self.setMinimumHeight(480)
        content = QWidget()
        # 主水平布局：player_panel  | side_panel
        main_layout = QHBoxLayout(content)
        main_layout.setContentsMargins(0, 0, 0, 0)
        main_layout.setSpacing(0)
        self.addWidget(content)

        # ====================  左：player_panel  ====================
        # 始终可见的竖排播放器，固定宽度不随侧面板伸缩
        self.player_panel = QWidget()
        self.player_panel.setMaximumWidth(320)
        player_layout = QVBoxLayout(self.player_panel)
        player_layout.setContentsMargins(16, 16, 16, 16)
        player_layout.setSpacing(12)

        # -- 搜索输入框（回车触发搜索并展开侧面板） --
        self.input = XLineEdit(size=XSize.SMALL, prefix_icon=IconName.SEARCH,
                               placeholder='搜索歌名 / 演唱者, 音源来自bilibili')


        player_layout.addWidget(self.input)
        player_layout.addStretch(1)

        # -- 唱片图 --
        self.records_img = XImage(source=resource_path('records.png'), min_size=128)
        player_layout.addWidget(self.records_img, 0, Qt.AlignCenter)

        # -- 歌曲名 --
        self.song_name = XLabel(text='开源免费，好用请给项目点个Star')
        self.song_name.setFixedWidth(220)
        player_layout.addWidget(self.song_name, 0, Qt.AlignCenter)

        player_layout.addStretch(1)

        # -- 播放控制按钮（⏮ ⏸ ⏭） --
        controls_row = QHBoxLayout()
        controls_row.setSpacing(8)
        controls_row.addStretch()
        self.last_btn = XPushButton(icon=IconName.GO_START, variant=XButtonVariant.TEXT,
                                    size=XSize.LARGE, color=XColor.SECONDARY)
        self.play_btn = XPushButton(icon=IconName.PLAY, variant=XButtonVariant.TEXT,
                                    size=XSize.LARGE, color=XColor.SECONDARY)
        self.next_btn = XPushButton(icon=IconName.GO_END, variant=XButtonVariant.TEXT,
                                    size=XSize.LARGE, color=XColor.SECONDARY)
        controls_row.addWidget(self.last_btn)
        controls_row.addWidget(self.play_btn)
        controls_row.addWidget(self.next_btn)
        controls_row.addStretch()
        player_layout.addLayout(controls_row)

        # -- 操作按钮行（🔊 ❤ ⬇） --
        action_row = QHBoxLayout()
        action_row.setSpacing(16)
        action_row.addStretch()
        self.volume_btn = XPushButton(icon=IconName.VOLUME_UP, variant=XButtonVariant.TEXT,
                                      size=XSize.SMALL, color=XColor.SECONDARY)
        self.fav_btn = XPushButton(icon=IconName.LIKE_FILL, variant=XButtonVariant.TEXT,
                                   size=XSize.SMALL, color=XColor.DANGER)
        self.dl_btn = XPushButton(icon=IconName.DOWNLOAD, variant=XButtonVariant.TEXT,
                                  size=XSize.SMALL, color=XColor.SUCCESS)
        action_row.addWidget(self.volume_btn)
        action_row.addWidget(self.fav_btn)
        action_row.addWidget(self.dl_btn)
        action_row.addStretch()
        player_layout.addLayout(action_row)

        # -- 进度条 + 时间标签 --
        time_row = QHBoxLayout()
        time_row.setSpacing(6)
        self.time_elapsed = XLabel(text='00:00').set_font_size(12).set_color(XColor.SECONDARY)
        self.time_total = XLabel(text='00:00').set_font_size(12).set_color(XColor.SECONDARY)
        self.progress = XSlider(groove_height=3, color=XColor.SECONDARY)
        time_row.addWidget(self.time_elapsed)
        time_row.addWidget(self.progress)
        time_row.addWidget(self.time_total)
        player_layout.addLayout(time_row)


        # ============  右：side_panel（默认隐藏）  ============
        self.side_panel = QWidget()
        self.side_panel.setMinimumWidth(380)
        side_layout = QVBoxLayout(self.side_panel)
        side_layout.setContentsMargins(0, 0, 11, 11)
        side_layout.setSpacing(0)

        # -- XTabWidget：搜索 / 收藏 / 下载 / 列表，各持独立表格 --
        self.xtab = XTabWidget()

        # Tab 0: 搜索
        self.search_page = QWidget()
        _sl = QVBoxLayout(self.search_page)
        _sl.setContentsMargins(0, 0, 0, 0)
        self.search_table = XTableWidget(style=XTableWidget.Style.STRIPED)
        self.search_table.set_headers(['标题', '时长'])
        self.search_table.set_column_widths([-1, 100])
        self.search_table.setContextMenuPolicy(Qt.CustomContextMenu)
        self.search_table.customContextMenuRequested.connect(
            lambda pos, t=self.search_table: self._show_context_menu(pos, t))
        self.search_table.cellDoubleClicked.connect(
            lambda r, c, t=self.search_table: self._on_table_double_clicked(r, c, t))
        self.search_pagination = XPagination(total=0, page_size=10)
        self.search_pagination.hide()
        self.search_pagination.pageChanged.connect(self.on_page_changed)
        _sl.addWidget(self.search_table)
        _sl.addWidget(self.search_pagination)
        self.xtab.addTab(self.search_page, '搜索')

        # Tab 1: 收藏
        _fp = QWidget()
        _fl = QVBoxLayout(_fp)
        _fl.setContentsMargins(0, 0, 0, 0)
        self.fav_table = XTableWidget(style=XTableWidget.Style.STRIPED)
        self.fav_table.set_headers(['标题', '时长'])
        self.fav_table.set_column_widths([-1, 100])
        self.fav_table.setContextMenuPolicy(Qt.CustomContextMenu)
        self.fav_table.customContextMenuRequested.connect(
            lambda pos, t=self.fav_table: self._show_context_menu(pos, t))
        self.fav_table.cellDoubleClicked.connect(
            lambda r, c, t=self.fav_table: self._on_table_double_clicked(r, c, t))
        _fl.addWidget(self.fav_table)
        self.xtab.addTab(_fp, '收藏')

        # Tab 2: 下载记录
        _dp = QWidget()
        _dl = QVBoxLayout(_dp)
        _dl.setContentsMargins(0, 0, 0, 0)
        self.dl_table = XTableWidget(style=XTableWidget.Style.STRIPED)
        self.dl_table.set_headers(['标题', '下载时间'])
        self.dl_table.set_column_widths([-1, -1])
        self.dl_table.setContextMenuPolicy(Qt.CustomContextMenu)
        self.dl_table.customContextMenuRequested.connect(
            lambda pos, t=self.dl_table: self._show_context_menu(pos, t))
        self.dl_table.cellDoubleClicked.connect(
            lambda r, c, t=self.dl_table: self._on_table_double_clicked(r, c, t))
        _dl.addWidget(self.dl_table)
        self.xtab.addTab(_dp, '下载')

        # Tab 3: 播放列表
        _pp = QWidget()
        _pl = QVBoxLayout(_pp)
        _pl.setContentsMargins(0, 0, 0, 0)
        self.playlist_table = XTableWidget(style=XTableWidget.Style.STRIPED)
        self.playlist_table.set_headers(['标题', '时长'])
        self.playlist_table.set_column_widths([-1, 100])
        self.playlist_table.setContextMenuPolicy(Qt.CustomContextMenu)
        self.playlist_table.customContextMenuRequested.connect(
            lambda pos, t=self.playlist_table: self._show_context_menu(pos, t))
        self.playlist_table.cellDoubleClicked.connect(
            lambda r, c, t=self.playlist_table: self._on_table_double_clicked(r, c, t))
        _pl.addWidget(self.playlist_table)
        self.xtab.addTab(_pp, '列表')

        side_layout.addWidget(self.xtab)

        # ============  音量弹出面板（QSlider 垂直，默认隐藏）  ============
        self.volume_popup = QFrame(self)
        # 用 Popup 标志实现点击外部自动关闭
        self.volume_popup.setWindowFlags(
            Qt.Popup | Qt.FramelessWindowHint | Qt.NoDropShadowWindowHint
        )
        self.volume_popup.setFixedSize(32, 80)
        self.volume_popup.setAttribute(Qt.WA_TranslucentBackground)

        self.volume_popup.setStyleSheet(
            'QFrame{background-color: transparent; border: none;}'
        )
        popup_inner = QVBoxLayout(self.volume_popup)
        popup_inner.setContentsMargins(6, 6, 6, 6)
        self.volume_slider = XSlider(orientation=Qt.Vertical, groove_height=3, color=XColor.SECONDARY)

        self.volume_slider.setRange(0, 100)
        self.volume_slider.setValue(80)
        popup_inner.addWidget(self.volume_slider, 0, Qt.AlignCenter)

        # ====================  组装  ====================
        main_layout.addWidget(self.player_panel)
        self.divider = XDivider(vertical=True)
        self.divider.setVisible(False)
        main_layout.addWidget(self.divider)

        main_layout.addWidget(self.side_panel)
        self.toggle_panel_btn = XPushButton(icon=IconName.RIGHT_DOUBLE, variant=XButtonVariant.TEXT,
                                            color=XColor.SECONDARY)
        self.github_btn = XPushButton(icon=IconName.GITHUB, variant=XButtonVariant.TEXT, size=XSize.SMALL,
                                            color=XColor.SECONDARY)
        self.github_btn.clicked.connect(lambda :webbrowser.open_new_tab('https://github.com/bmscriptsbox/bimusic'))

        self.add_title_bar_widget(self.github_btn)
        self.add_title_bar_widget(self.toggle_panel_btn)
        # 默认隐藏侧面板
        self.side_panel.hide()


if __name__ == '__main__':
    app = QApplication(sys.argv)
    app.setQuitOnLastWindowClosed(False)
    demo = BiMusicWidget()
    demo.show()
    sys.exit(app.exec_())








