"""Read-only personal chess review MCP. Completed games only."""
import io
import os
import re
import shutil
import time
from pathlib import Path
import requests
import chess
import chess.pgn
import chess.engine
from mcp.server.fastmcp import FastMCP

mcp = FastMCP('Personal Chess Coach')
PLAYER = os.getenv('CHESS_USERNAME', '').lower()
if not re.fullmatch(r'[a-z0-9_-]{1,40}', PLAYER):
    raise ValueError('Invalid CHESS_USERNAME')
BASE = 'https://api.chess.com/pub/player/' + PLAYER
SESSION = requests.Session()
SESSION.headers['User-Agent'] = 'PersonalChessReview/1.0 (Chess.com username: ' + PLAYER + ')' 
CACHE = {}

def get(path=''):
    now = time.monotonic()
    if path in CACHE and now - CACHE[path][0] < 60:
        return CACHE[path][1]
    try:
        r = SESSION.get(BASE + path, timeout=15)
        r.raise_for_status()
        data = r.json()
    except requests.RequestException as e:
        raise RuntimeError(f'Chess.com request failed: {e}') from e
    CACHE[path] = (now, data)
    return data

def archives():
    return [m.group(1) for url in get('/games/archives').get('archives', [])
            if (m := re.search(r'/(\d{4}/\d{2})$', url))]

def monthly(month):
    if not re.fullmatch(r'\d{4}/(?:0[1-9]|1[0-2])', month):
        raise ValueError('Month must be YYYY/MM')
    return [g for g in get('/games/' + month).get('games', []) if g.get('pgn') and g.get('end_time')]

def summary(g):
    return {k:g.get(k) for k in ('url','uuid','end_time','time_class','time_control','rated','rules','white','black','eco')}

def recent(limit, time_class=''):
    found=[]
    for month in reversed(sorted(archives())):
        found.extend(g for g in monthly(month) if not time_class or g.get('time_class') == time_class)
        if len(found) >= limit:
            break
    return sorted(found,key=lambda g:g['end_time'],reverse=True)[:limit]

def locate(game_id, month=''):
    if not game_id or len(game_id)>250:
        raise ValueError('Provide the game URL, UUID or numeric ID from list_games')
    for m in ([month] if month else reversed(sorted(archives()))):
        for g in monthly(m):
            url=g.get('url','').rstrip('/')
            if game_id in (url,g.get('uuid'),url.rsplit('/',1)[-1]):
                return g
    raise ValueError('Completed game not found')

def parsed(g):
    game=chess.pgn.read_game(io.StringIO(g['pgn']))
    if game is None or game.errors or not game.board().is_valid():
        raise ValueError('Invalid PGN')
    if type(game.board()) is not chess.Board or game.board().chess960:
        raise ValueError('Only standard chess is supported for engine analysis')
    return game

def engine_path():
    return os.getenv('STOCKFISH_PATH') or shutil.which('stockfish') or next((str(p) for p in Path(__file__).parent.glob('stockfish*.exe') if p.is_file()),None) or next((str(p) for p in (Path(__file__).parent / 'engine').rglob('stockfish*.exe') if p.is_file()),None)

def start_engine():
    path=engine_path()
    if not path:
        raise RuntimeError('Stockfish not found. Put stockfish*.exe next to server.py or set STOCKFISH_PATH.')
    return chess.engine.SimpleEngine.popen_uci(path,timeout=15)

def evaluate(engine,board,depth):
    if board.is_game_over():
        mate=0 if board.is_checkmate() else None
        cp=None if mate is not None else 0
        value=(-100000 if board.turn else 100000) if mate is not None else 0
        return {'white_cp':cp,'white_mate':mate,'white_score_for_comparison':value,'depth':None,'pv_uci':[],'pv_san':''}
    info=engine.analyse(board,chess.engine.Limit(depth=depth,time=0.35))
    score=info['score'].white()
    pv=info.get('pv',[])
    return {'white_cp':score.score(), 'white_mate':score.mate(), 'white_score_for_comparison':score.score(mate_score=100000), 'depth':info.get('depth'), 'pv_uci':[m.uci() for m in pv[:8]], 'pv_san':board.variation_san(pv[:8])}

@mcp.tool()
def get_profile() -> dict:
    """Return the configured Chess.com player's public profile and rating statistics."""
    return {'profile':get(), 'stats':get('/stats')}

@mcp.tool()
def list_games(limit:int=10,time_class:str='') -> list[dict]:
    """List recent completed games, most recent first. Filter by blitz, rapid, bullet, or daily."""
    return [summary(g) for g in recent(max(1,min(limit,50)),time_class)]

@mcp.tool()
def get_game(game_id:str='',month:str='') -> dict:
    """Fetch a completed game's full PGN and metadata. Empty game_id selects the latest game. Optional month YYYY/MM."""
    if game_id:
        g=locate(game_id,month)
    else:
        games=recent(1)
        if not games: raise ValueError('No completed games found')
        g=games[0]
    result={**summary(g),'pgn':g['pgn']}
    if g.get('rules')=='chess':
        game=parsed(g)
        result['initial_fen']=game.board().fen()
        result['moves_uci']=[m.uci() for m in game.mainline_moves()]
    return result

@mcp.tool()
def analyze_game(game_id:str='',depth:int=15,start_ply:int=0,max_plies:int=40,month:str='') -> dict:
    """Analyze a segment of a completed game with local Stockfish. start_ply is zero-based. Each evaluation is bounded to 0.35 seconds; call again for subsequent segments. No live game assistance."""
    g=get_game(game_id,month)
    game=parsed(g)
    moves=list(game.mainline_moves()); board=game.board()
    depth=max(6,min(depth,22)); begin=max(0,min(start_ply,len(moves))); end=min(len(moves),begin+max(1,min(max_plies,40)))
    for move in moves[:begin]: board.push(move)
    rows=[]
    with start_engine() as eng:
        prev=evaluate(eng,board,depth)
        for i in range(begin,end):
            move=moves[i]; color=board.turn; san=board.san(move); fen=board.fen(); best=prev
            board.push(move); after=evaluate(eng,board,depth)
            delta=(best['white_score_for_comparison']-after['white_score_for_comparison'])*(1 if color else -1)
            rows.append({'ply':i+1,'move':san,'uci':move.uci(),'side':'white' if color else 'black','fen_before':fen,'before':best,'after':after,'approx_cp_loss':max(0,delta) if best['white_mate'] is None and after['white_mate'] is None else None})
            prev=after
    return {'url':g['url'],'total_plies':len(moves),'start_ply':begin,'next_start_ply':end if end<len(moves) else None,'moves':rows,'note':'Approximate bounded engine evaluations, not Chess.com accuracy. Scores are from White perspective.'}

@mcp.tool()
def analyze_game_position(game_id:str,ply:int,depth:int=18,month:str='') -> dict:
    """Analyze one position from a completed game (ply=0 is initial position)."""
    game=parsed(get_game(game_id,month)); board=game.board(); moves=list(game.mainline_moves())
    if not 0<=ply<=len(moves): raise ValueError('ply out of range')
    for move in moves[:ply]: board.push(move)
    if board.is_game_over(): return {'fen':board.fen(),'result':board.result(),'terminal':True}
    with start_engine() as eng:
        return {'fen':board.fen(),**evaluate(eng,board,max(6,min(depth,22)))}

@mcp.tool()
def check_setup() -> dict:
    """Check network access to the configured player's API and local Stockfish availability."""
    result={'username':PLAYER,'stockfish_path':engine_path()}
    try: result['chesscom_ok']=bool(get().get('username'))
    except Exception as e: result['chesscom_error']=str(e)
    try:
        with start_engine() as eng: result['stockfish']=eng.id
    except Exception as e: result['stockfish_error']=str(e)
    return result

if __name__=='__main__':
    import sys
    if '--check' in sys.argv:
        import json
        print(json.dumps(check_setup(),ensure_ascii=False,indent=2))
    else:
        mcp.run(transport='stdio')
