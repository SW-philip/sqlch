import json
import logging
import os
import socket
import threading
import time
from pathlib import Path
from typing import Any

from sqlch.core import awake, curation, discover, follows, library, loudness, player, playqueue, progress, transport, watcher
from sqlch.core.paths import runtime_dir
from sqlch.core.urlcheck import is_http, is_stream_url
from sqlch.sources import youtube

log = logging.getLogger(__name__)


def control_sock() -> Path:
    return runtime_dir() / "control.sock"


def _reply(conn: socket.socket, obj: dict[str, Any]):
    data = (json.dumps(obj) + '\n').encode()
    conn.sendall(data)


TRACK_EVERY = 5  # seconds between playhead samples
_FLUSH_BEFORE = {'stop', 'play', 'play_item', 'next', 'prev', 'queue_play', 'set_mode'}


def track_once() -> None:
    """Save the playhead of the playing video so it can be resumed or marked watched."""
    cur = player.current()
    if not cur or cur.get('type') != 'item':
        return
    item = cur.get('item') or {}
    if item.get('kind') != 'video' or not item.get('source') or not item.get('id'):
        return
    pos, dur = player.item_progress()
    # mpv reports nothing or 0 until the file is loaded; recording that would
    # wipe a saved resume point.
    if not isinstance(pos, (int, float)) or pos < 1:
        return
    progress.record(item['source'], item['id'], pos, dur)


def sample_once() -> None:
    """One playhead sample: the video's watch progress, the parked position
    the queue resumes from, and whether the screen should stay awake."""
    for sample in (track_once, transport.park, awake.update):
        try:
            sample()
        except Exception:
            pass


def _track_loop() -> None:
    while True:
        time.sleep(TRACK_EVERY)
        sample_once()


def _tick_loop() -> None:
    while True:
        time.sleep(transport.tick_delay())
        try:
            transport.tick()
        except Exception:
            pass


def _admit(st: dict[str, Any], tags: Any, bitrate: Any) -> None:
    reason = curation.admit(st['id'], st['url'], tags,
                            bitrate if isinstance(bitrate, int) else None)
    if reason:
        watcher.push(f"{st['name']}: no probation, {reason}")
    else:
        watcher.push(f"{st['name']} is on probation for {curation.PROBATION_DAYS} days")


def _handle(msg: dict[str, Any]) -> dict[str, Any]:
    cmd = msg.get('cmd')
    if cmd in _FLUSH_BEFORE:
        try:
            track_once()
        except Exception:
            pass
    if cmd == 'ping':
        return {'ok': True, 'msg': 'pong'}
    if cmd == 'status':
        from sqlch.core import recorder
        cur, now = player.current(), player.now_playing_info()
        resp = {'ok': True, 'status': player.status_string(now), 'now': now, 'current': cur,
                'recording': recorder.status(), 'preview': player.previewing()}
        if cur:
            resp['paused'] = player.is_paused()
        if cur and cur.get('type') == 'item':
            resp['position'], resp['duration'] = player.item_progress()
            resp['can_skip'] = player.can_skip()
        elif cur:
            resp['timeshift'] = player.timeshift()
            shown = player.displayed_title()
            if shown:
                resp['displayed_icy'] = shown
        state = playqueue.read()
        resp['mode'], resp['queue_len'] = state['mode'], len(state['entries'])
        return resp
    if cmd == 'stop':
        transport.stop()
        return {'ok': True}
    if cmd == 'pause':
        player.pause()
        return {'ok': True}
    if cmd == 'play':
        q = (msg.get('query') or '').strip()
        if not q:
            return {'ok': False, 'error': 'missing query'}
        if q == '__last__':
            st = library.last_played_station()
            if not st:
                return {'ok': False, 'error': 'no last played station'}
            transport.start_station(st)
            return {'ok': True}
        st = library.find_station(q)
        if not st:
            results = discover.search(q)
            if len(results) == 1:
                st = library.add_station(
                    name=results[0].get('name') or 'unknown',
                    url=results[0].get('url'),
                    allow_existing=True,
                )
            else:
                return {
                    'ok': False,
                    'error': f'could not resolve: {q}',
                    'results': results[:10],
                }
        transport.start_station(st)
        return {'ok': True, 'station': {'id': st.get('id'), 'name': st.get('name')}}
    if cmd == 'play_item':
        item = msg.get('item')
        if not isinstance(item, dict):
            return {'ok': False, 'error': 'missing item'}
        context = msg.get('context')
        opts = {'mode': msg['mode']} if msg.get('mode') is not None else {}
        try:
            transport.start_item(item, context=context if isinstance(context, list) else None,
                                 resume=bool(msg.get('resume')), **opts)
        except transport.PlayError as e:
            return {'ok': False, 'error': str(e)}
        return {'ok': True}
    if cmd == 'seek':
        try:
            pos = float(msg['pos'])
        except (KeyError, TypeError, ValueError):
            return {'ok': False, 'error': 'missing pos'}
        player.seek(pos)
        return {'ok': True}
    if cmd == 'seek_rel':
        try:
            delta = float(msg['delta'])
        except (KeyError, TypeError, ValueError):
            return {'ok': False, 'error': 'missing delta'}
        player.seek_relative(delta)
        return {'ok': True}
    if cmd == 'go_live':
        player.go_live()
        return {'ok': True}
    if cmd == 'stop_preview':
        player.stop_preview()
        return {'ok': True}
    if cmd == 'preview':
        url = (msg.get('url') or '').strip()
        if not url:
            return {'ok': False, 'error': 'missing url'}
        dur = int(msg.get('duration') or 10)
        player.preview(url, duration=dur)
        return {'ok': True}
    if cmd == 'next':
        transport.next_cmd()
        return {'ok': True}
    if cmd == 'prev':
        transport.prev_cmd()
        return {'ok': True}
    if cmd == 'record':
        from sqlch.core import recorder
        action = msg.get('action') or 'toggle'
        mode = msg.get('mode') or 'full'
        if action == 'status':
            return {'ok': True, 'recording': recorder.status()}
        if action == 'stop':
            return recorder.stop()
        if action not in ('start', 'toggle'):
            return {'ok': False, 'error': f'unknown record action: {action}'}
        if action == 'toggle' and recorder.status()['active']:
            return recorder.stop()
        cur = player.current() or {}
        return recorder.start(mode, cur.get('item'))
    if cmd == 'toggle_favorite':
        item = msg.get('item')
        if not isinstance(item, dict):
            return {'ok': False, 'error': 'missing item'}
        try:
            return {'ok': True, 'favorite': follows.toggle_favorite(item)}
        except ValueError as e:
            return {'ok': False, 'error': str(e)}
    if cmd == 'follow':
        cid = msg.get('channel_id')
        if not isinstance(cid, str) or not youtube.valid_channel_id(cid):
            return {'ok': False, 'error': 'bad channel id'}
        name = msg.get('name')
        follows.follow(cid, name if isinstance(name, str) and name else cid)
        return {'ok': True}
    if cmd == 'unfollow':
        cid = msg.get('channel_id')
        if not isinstance(cid, str):
            return {'ok': False, 'error': 'bad channel id'}
        follows.unfollow(cid)
        return {'ok': True}
    if cmd == 'podcast_follow':
        item = msg.get('item')
        if not isinstance(item, dict) or not is_http(item.get('feed_url')):
            return {'ok': False, 'error': 'bad feed url'}
        follows.follow_podcast(item)
        return {'ok': True}
    if cmd == 'podcast_unfollow':
        feed = msg.get('feed_url')
        if not is_http(feed):
            return {'ok': False, 'error': 'bad feed url'}
        follows.unfollow_podcast(feed)
        return {'ok': True}
    if cmd == 'mark_watched':
        item = msg.get('item')
        if not isinstance(item, dict) or not item.get('source') or not item.get('id'):
            return {'ok': False, 'error': 'missing item'}
        progress.mark(item['source'], item['id'], bool(msg.get('watched', True)))
        return {'ok': True}
    if cmd == 'queue_add':
        try:
            entry = playqueue.make_entry(msg.get('kind'), msg.get('payload'))
        except ValueError as e:
            return {'ok': False, 'error': str(e)}
        if entry['kind'] == 'station' and not is_stream_url(entry['station']['url']):
            return {'ok': False, 'error': 'not a stream address'}
        if not playqueue.read()['entries'] and player.current() is None:
            # nothing waiting and nothing playing: a drop starts right away
            ok = transport.play_entry(entry)
            resp = {'ok': ok, 'uid': entry['uid'], 'played': True}
            if not ok:
                resp['error'] = 'could not play it'
            return resp
        at = msg.get('at')
        index = playqueue.add(entry, at=at if isinstance(at, int) else None,
                              play_next=bool(msg.get('play_next')))
        return {'ok': True, 'uid': entry['uid'], 'index': index, 'played': False}
    if cmd == 'queue_remove':
        if playqueue.remove(str(msg.get('uid'))):
            return {'ok': True}
        return {'ok': False, 'error': 'unknown uid'}
    if cmd == 'queue_move':
        to = msg.get('to')
        if not isinstance(to, int) or isinstance(to, bool):
            return {'ok': False, 'error': 'missing to'}
        if playqueue.move(str(msg.get('uid')), to):
            return {'ok': True}
        return {'ok': False, 'error': 'unknown uid'}
    if cmd == 'queue_clear':
        playqueue.clear()
        return {'ok': True}
    if cmd == 'queue_play':
        entry = playqueue.take(str(msg.get('uid')))
        if entry is None:
            return {'ok': False, 'error': 'unknown uid'}
        if transport.play_entry(entry):
            return {'ok': True}
        return {'ok': False, 'error': 'could not play it'}
    if cmd == 'set_mode':
        try:
            transport.set_mode(msg.get('mode'))
        except ValueError as e:
            return {'ok': False, 'error': str(e)}
        return {'ok': True}
    if cmd == 'curate':
        st = next((s for s in library.list_stations() if s['id'] == msg.get('id')), None)
        if st is None or not is_stream_url(st['url']):
            return {'ok': False, 'error': 'unknown station'}
        # the title probe can sit through a pre-roll ad, so don't hold the socket
        threading.Thread(target=_admit, args=(st, msg.get('tags'), msg.get('bitrate')),
                         daemon=True, name='admit').start()
        return {'ok': True}
    if cmd == 'drain_notices':
        return {'ok': True, 'notices': watcher.drain()}
    return {'ok': False, 'error': f'unknown cmd: {cmd}'}


def run_daemon():
    sock = control_sock()
    try:
        from sqlch.core import mpris_daemon
    except ImportError as e:  # a plain virtualenv has no gi or pydbus
        log.warning('no media controls over D-Bus: %s', e)
    else:
        threading.Thread(target=mpris_daemon.main, daemon=True, name='mpris').start()
    watcher.start(youtube.fetch_feed, youtube.poll_seconds)
    curation.start(watcher.push)
    loudness.start()
    try:
        playqueue.set_now(None)  # mpv did not survive the restart; nothing is playing
    except Exception:
        pass
    threading.Thread(target=_track_loop, daemon=True, name='progress').start()
    threading.Thread(target=_tick_loop, daemon=True, name='queue-tick').start()

    try:
        if sock.exists():
            sock.unlink()
    except Exception:
        pass

    srv = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    srv.bind(str(sock))
    os.chmod(sock, 0o600)
    srv.listen(16)

    while True:
        conn, _ = srv.accept()
        try:
            buf = b''
            while not buf.endswith(b'\n'):
                chunk = conn.recv(4096)
                if not chunk:
                    break
                buf += chunk
            if not buf:
                _reply(conn, {'ok': False, 'error': 'empty request'})
                continue
            msg = json.loads(buf.decode('utf-8', errors='replace'))
            resp = _handle(msg)
            _reply(conn, resp)
        except Exception as e:
            _reply(conn, {'ok': False, 'error': str(e)})
        finally:
            try:
                conn.close()
            except Exception:
                pass
