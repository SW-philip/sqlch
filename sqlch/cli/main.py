import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import NoReturn

from sqlch.core import client, curation, curation_db, discover, library, player, playqueue
from sqlch.core.daemon import run_daemon
from sqlch.core.urlcheck import is_stream_url

HELP = (
    'sqlch — radio, podcasts, video and music from one daemon\n'
    '\n'
    'Usage:\n'
    '  sqlch daemon\n'
    '  sqlch status\n'
    '  sqlch play <id|name|index|url>\n'
    '  sqlch play-last\n'
    '  sqlch pause\n'
    '  sqlch stop\n'
    '  sqlch next | prev                (the queue or your stations)\n'
    '  sqlch record [--full|--track]    (start; shows status if active)\n'
    '  sqlch record stop\n'
    '  sqlch tui\n'
    '\n'
    'Library:\n'
    '  sqlch list\n'
    '  sqlch presets                    (stations that made it through probation)\n'
    '  sqlch info <id>\n'
    '  sqlch add <number|name>          (from the last search)\n'
    '  sqlch edit <id>\n'
    '  sqlch rm <id>\n'
    '\n'
    'Discovery:\n'
    '  sqlch search <query>\n'
    '  sqlch preview <index|url>\n'
    '\n'
    'Spotify:\n'
    '  sqlch spotify-login [--port N]   (log in to see your playlists)\n'
    '  sqlch spotify-logout\n'
    '\n'
    'Queue:\n'
    '  sqlch queue                      (list entries and the mode)\n'
    '  sqlch queue add <id|name|url>    (add a station)\n'
    '  sqlch queue clear\n'
    '  sqlch mode [radio|media]         (what next/prev walk)\n'
)


def main():
    argv = sys.argv[1:]
    if not argv:
        print(status())
        return
    if argv[0] in ('-h', '--help', 'help'):
        print(HELP)
        return
    cmd, *args = argv
    if cmd == 'daemon':
        run_daemon()
        return
    if cmd == 'tui':
        from sqlch.tui.app import main as tui_main
        tui_main()
        return
    dispatch_command(cmd, args)


def _fail(msg) -> NoReturn:
    print(f'sqlch: {msg}', file=sys.stderr)
    sys.exit(1)


def _usage(text: str) -> NoReturn:
    print(f'usage: {text}', file=sys.stderr)
    sys.exit(2)


def _search_result(number: str) -> dict:
    """The 1-based result of the last search."""
    results = discover.load_last_search()
    idx = int(number) - 1
    if not 0 <= idx < len(results):
        _fail(f'no result {number} in the last search')
    return results[idx]


def daemon_call(payload: dict):
    """The daemon's reply, or None if it isn't running."""
    try:
        return client.call(payload)
    except TimeoutError:
        _fail('the daemon did not answer in time')


def status():
    resp = daemon_call({'cmd': 'status'})
    if resp:
        return resp.get('status', 'sqlch: unknown')
    return player.status_string()


SPOTIFY_LOGIN_USAGE = 'sqlch spotify-login [--port N]'


def _valid_port(port: int) -> bool:
    return 1 <= port <= 65535


def spotify_login_cmd(args: list[str]) -> None:
    from sqlch.core import spotify_auth
    from sqlch.sources import spotify
    if args == []:
        port = spotify.redirect_port()
        if not _valid_port(port):
            print(f'sqlch: sources.spotify.redirect_port must be 1-65535, got {port}',
                  file=sys.stderr)
            sys.exit(2)
    elif len(args) == 2 and args[0] == '--port':
        try:
            port = int(args[1])
        except ValueError:
            port = 0
        if not _valid_port(port):
            _usage(SPOTIFY_LOGIN_USAGE)
    else:
        _usage(SPOTIFY_LOGIN_USAGE)
    cid = spotify.client_id()
    if cid is None:
        _fail('no Spotify credentials; put SPOTIFY_CLIENT_ID and '
              f'SPOTIFY_CLIENT_SECRET in {spotify.DEFAULT_ENV_FILE}')
    try:
        spotify_auth.login(cid, port)
    except KeyboardInterrupt:
        print('sqlch: login cancelled', file=sys.stderr)
        sys.exit(130)
    except spotify_auth.AuthError as e:
        _fail(f'spotify login failed: {e}')
    print('sqlch: logged in to Spotify')


def spotify_logout_cmd() -> None:
    from sqlch.core import spotify_auth
    spotify_auth.clear()
    print('sqlch: logged out of Spotify')


QUEUE_USAGE = 'sqlch queue [list | add <id|name|url> | clear]'
MODE_USAGE = 'sqlch mode [radio|media]'


def _queue_call(payload: dict) -> None:
    resp = daemon_call(payload)
    if resp is None:
        _fail('daemon not running')
    if not resp.get('ok', True):
        _fail(resp.get('error') or 'daemon refused')


def queue_cmd(args: list[str]) -> None:
    sub = args[0] if args else 'list'
    if sub == 'list':
        state = playqueue.read()
        print(f"mode: {state['mode']}")
        if state['now']:
            print(f"now:  {playqueue.entry_label(state['now'])}")
        for i, entry in enumerate(state['entries'], 1):
            print(f"{i:>3}. {playqueue.entry_label(entry)}")
        return
    if sub == 'clear':
        _queue_call({'cmd': 'queue_clear'})
        return
    if sub == 'add':
        query = ' '.join(args[1:]).strip()
        if not query:
            _usage(QUEUE_USAGE)
        st = library.find_station(query)
        if st is None and is_stream_url(query):
            st = {'name': query, 'url': query}
        if st is None:
            _fail(f'no station or stream called {query!r}')
        _queue_call({'cmd': 'queue_add', 'kind': 'station',
                     'payload': {'id': st.get('id'), 'name': st.get('name'),
                                 'url': st.get('url')}})
        return
    _usage(QUEUE_USAGE)


def mode_cmd(args: list[str]) -> None:
    if not args:
        print(playqueue.read()['mode'])
        return
    if len(args) != 1 or args[0] not in playqueue.MODES:
        _usage(MODE_USAGE)
    _queue_call({'cmd': 'set_mode', 'mode': args[0]})


def dispatch_command(cmd: str, args: list[str]) -> None:
    if cmd == 'spotify-login':
        spotify_login_cmd(args)
        return
    if cmd == 'spotify-logout':
        if args:
            _usage('sqlch spotify-logout')
        spotify_logout_cmd()
        return
    if cmd == 'queue':
        queue_cmd(args)
        return
    if cmd == 'mode':
        mode_cmd(args)
        return
    if cmd == 'status':
        print(status())
        return
    if cmd == 'stop':
        if daemon_call({'cmd': 'stop'}) is None:
            player.stop()
        return
    if cmd == 'pause':
        if daemon_call({'cmd': 'pause'}) is None:
            player.pause()
        return
    if cmd == 'play-last':
        resp = daemon_call({'cmd': 'play', 'query': '__last__'})
        if resp is None:
            st = library.last_played_station()
            if st:
                player.play_station(st)
            else:
                _fail('no last played station')
        elif not resp.get('ok'):
            _fail(resp.get('error', 'play failed'))
        return
    if cmd == 'play':
        play_cmd(args)
        return
    if cmd == 'list':
        list_cmd()
        return
    if cmd == 'presets':
        presets_cmd()
        return
    if cmd == 'info':
        info_cmd(args)
        return
    if cmd == 'add':
        add_cmd(args)
        return
    if cmd == 'edit':
        edit_cmd(args)
        return
    if cmd == 'rm':
        rm_cmd(args)
        return
    if cmd == 'search':
        search_cmd(args)
        return
    if cmd == 'preview':
        preview_cmd(args)
        return
    if cmd == 'record':
        record_cmd(args)
        return
    if cmd == 'next':
        _queue_call({'cmd': 'next'})
        return
    if cmd == 'prev':
        _queue_call({'cmd': 'prev'})
        return
    _fail(f'unknown command: {cmd}')


def _station_for(query: str) -> dict | None:
    """What `play` was given: a saved station, a search result or a stream URL."""
    station = library.find_station(query)
    if query.isdigit():
        # a number is a search result, unless it is all of a station's name
        if station and query in (station['id'], station['name']):
            return station
        return library.add_discovered_station(_search_result(query))
    if station is None and '://' in query:
        return library.add_stream_url(query)
    return station


def play_cmd(args: list[str]) -> None:
    if not args:
        _usage('sqlch play <id|name|index|url>')
    query = ' '.join(args)
    try:
        station = _station_for(query)
    except ValueError as e:
        _fail(e)
    # the daemon looks an unknown name up on RadioBrowser
    resp = daemon_call({'cmd': 'play', 'query': station['id'] if station else query})
    if resp is None:
        if station is None:
            _fail(f'no station or stream called {query!r}')
        player.play_station(station)
    elif not resp.get('ok'):
        _fail(resp.get('error', 'play failed'))


def list_cmd() -> None:
    stations = library.list_stations()
    if not stations:
        print('No stations saved.')
        return
    for st in stations:
        print(f"{st['id']:20} {st['name']}")


def presets_cmd() -> None:
    states = curation.states()
    stations = [(st, states[st['id']]) for st in library.list_stations() if st['id'] in states]
    presets = [(st, s) for st, s in stations if s['status'] == 'preset']
    waiting = [(st, s) for st, s in stations if s['status'] == 'candidate']
    if not presets:
        print('No presets yet.')
    for st, s in sorted(presets, key=lambda p: -(p[1]['score'] or 0)):
        print(f"{st['id']:20} {st['name']}  ({s['score'] or 0:.0%} new to you)")
    if waiting:
        print('\nOn probation:')
        for st, s in waiting:
            print(f"{st['id']:20} {st['name']}  ({curation.days_left(s)} days left)")


def info_cmd(args: list[str]) -> None:
    if not args:
        _usage('sqlch info <station-id>')
    st = library.find_station(args[0])
    if not st:
        _fail('station not found')
    if curation.states().get(st['id']):
        with curation_db.session() as conn:
            st['curation'] = curation.report(conn, st['id'])
    print(json.dumps(st, indent=2))


def add_cmd(args: list[str]) -> None:
    if not args:
        _usage('sqlch add <number|name>')
    query = ' '.join(args)
    results = discover.load_last_search()
    if not results:
        _fail('nothing to add from; run `sqlch search` first')
    if query.isdigit():
        chosen = _search_result(query)
    else:
        q = query.lower()
        matches = [r for r in results if q in (r.get('name') or '').lower()]
        if not matches:
            _fail(f'no result called {query!r} in the last search')
        if len(matches) > 1:
            names = ''.join(f"\n  {m['name']}" for m in matches)
            _fail(f'{query!r} matches more than one result:{names}')
        chosen = matches[0]
    try:
        st = library.add_station(name=chosen.get('name') or 'Unknown', url=chosen.get('url'),
                                 tags=discover.split_tags(chosen.get('tags')))
    except ValueError as e:
        _fail(e)
    print(f"Added: {st['name']}")
    reason = curation.admit(st['id'], st['url'], st['tags'], chosen.get('bitrate'))
    if reason:
        print(f'No probation: {reason}.')
    else:
        print(f'On probation for {curation.PROBATION_DAYS} days.')


def edit_cmd(args: list[str]) -> None:
    if not args:
        _usage('sqlch edit <station-id>')
    st = library.find_station(args[0])
    if not st:
        _fail('station not found')
    editor = os.environ.get('EDITOR') or os.environ.get('VISUAL') or 'nano'
    with tempfile.NamedTemporaryFile('w+', suffix='.json', delete=False) as tf:
        json.dump(st, tf, indent=2)
        tf.flush()
        subprocess.call([editor, tf.name])
    edited = json.loads(Path(tf.name).read_text())
    edited['id'] = st['id']
    library.update_station(st['id'], edited)
    print(f"Updated station: {st['id']}")


def rm_cmd(args: list[str]) -> None:
    if not args:
        _usage('sqlch rm <station-id>')
    if library.remove_station(args[0]):
        print('Removed.')
    else:
        _fail('station not found')


def search_cmd(args: list[str]) -> None:
    if not args:
        _usage('sqlch search <query>')
    results = discover.search(' '.join(args))
    discover.save_last_search(results)
    if not results:
        print('No results.')
        return
    for i, st in enumerate(results, 1):
        print(
            f"[{i:2}] {st.get('name', 'Unknown')}\n"
            f"     {st.get('country', '-')} | {st.get('codec', '-')} {st.get('bitrate', '-')}kbps\n"
            f"     url: {st.get('url', '-')}\n"
        )


def record_cmd(args: list[str]) -> None:
    if args and args[0] == 'stop':
        resp = daemon_call({'cmd': 'record', 'action': 'stop'})
        if resp is None:
            _fail('daemon not running (recording needs it)')
        if not resp.get('ok'):
            _fail(resp.get('error', 'record stop failed'))
        print('Recording stopped.')
        return

    mode = 'track' if '--track' in args else 'full'
    status_resp = daemon_call({'cmd': 'record', 'action': 'status'})
    if status_resp is None:
        _fail('daemon not running (recording needs it)')

    rec = status_resp.get('recording') or {}
    if rec.get('active'):
        m, s = divmod(int(rec.get('elapsed', 0)), 60)
        print(f"● recording ({rec.get('mode')}) "
              f"{rec.get('station') or ''} — {m:02d}:{s:02d}")
        print("  'sqlch record stop' to stop")
        return

    resp = daemon_call({'cmd': 'record', 'action': 'start', 'mode': mode})
    if not resp or not resp.get('ok'):
        _fail((resp or {}).get('error', 'record failed'))
    st = (resp.get('recording') or {}).get('station')
    print(f"● recording ({mode})" + (f": {st}" if st else ""))


def preview_cmd(args: list[str]) -> None:
    if not args:
        _usage('sqlch preview <index|url>')
    url = _search_result(args[0])['url'] if args[0].isdigit() else args[0]
    resp = daemon_call({'cmd': 'preview', 'url': url})
    if resp is None:
        try:
            player.preview(url)
        except ValueError as e:
            _fail(e)
    elif not resp.get('ok'):
        _fail(resp.get('error', 'preview failed'))
