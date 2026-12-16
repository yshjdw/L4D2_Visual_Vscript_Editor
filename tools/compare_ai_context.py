"""Paired context comparison. Offline unless --live is explicitly passed."""
from __future__ import annotations

import argparse
from hashlib import sha256
import json
from pathlib import Path
import sys
from time import monotonic

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from l4visual import ai_provider
from l4visual.ai_session import Conversation, Usage, compact, initial_request
from l4visual.ai_tools import ToolSession
from l4visual.models import Project, ScriptDocument, Section
from l4visual.storage import save_project

CASES = {
    'round': 'Log ROUND START on round_start.',
    'hurt': 'On player_hurt resolve userid, check the player and print their name.',
    'think': 'Use Think to increment and print a counter every 0.5 seconds.',
    'include': 'Use IncludeScript and a utility.nut helper to print READY at round_start.',
    'round_variant': 'On round_end print FINISHED once per event.',
    'hurt_variant': 'Resolve the player after player_spawn. Print the player name only for a valid entity.',
    'think_variant': 'Every 2 seconds use Think to add 3 to a counter and print the result.',
    'include_variant': 'Load common/status.nut. Call its LogStatus function on round_end to print END.',
}


def trial(row, session, messages, tools, config, key, folder):
    start = monotonic()
    usage = Usage()
    completed = False
    errors = []
    attempts = 0
    try:
        for _ in range(16):
            attempts += 1
            result = ai_provider.complete(config,key,messages,tools,None,lambda:False)
            usage.add(result.get('usage') or {})
            if not result['calls']:
                completed = True
                break
            messages.append(ai_provider.assistant_message(result))
            for call in result['calls']:
                usage.calls += 1
                try:
                    response = session.execute(call['name'],call['arguments'])
                except ValueError as exc:
                    response = {'error':str(exc)[:1000]}
                    errors.append(response['error'])
                messages.append({'role':'tool','tool_call_id':call['id'],'content':compact(response)})
        if not completed:
            errors.append('round limit')
    except (ValueError,OSError,ai_provider.ProviderError) as exc:
        errors.append(str(exc))
    blocking = session.diagnostics()
    # A no-op does not qualify as a generated draft. Static validity alone cannot
    # establish whether the script implements the requested behavior.
    meaningful = any(s.blocks for d in session.draft.documents for s in d.sections)
    row.update(static_pass=completed and meaningful and not blocking,
               total_tokens=usage.total if usage.requests==attempts else None,
               input_tokens=usage.inputs if usage.total is not None else None,
               output_tokens=usage.outputs if usage.total is not None else None,
               cached_tokens=usage.cached, requests=attempts, tool_calls=usage.calls,
               errors=errors, blocking=blocking, elapsed_s=round(monotonic()-start,3))
    if session.revision:
        name = f"{row['case']}-{row['repeat']}-{row['profile']}.l4vp"
        save_project(folder/name,session.draft)
        row['artifact'] = name


def compare(repeats=1, *, live=None, folder=None):
    config = live or dict(ai_provider.default_config('openai'),tools_verified=True)
    key = ai_provider.get_api_key(config) if live else 'offline-placeholder'
    for name,question in CASES.items():
        project = Project(documents=[ScriptDocument('director_base_addon.nut',
                          [Section('events','MyEvents'),Section('init','Init',x=650)])])
        digest = sha256(compact(project.to_dict()).encode()).hexdigest()[:12]
        for repeat in range(repeats):
            # Rotate order to avoid always warming the cache for C.
            profiles = 'ABC' * 2
            offset = repeat % 3
            for profile in profiles[offset:offset+3]:
                session = ToolSession(project,project.documents[0].id,profile=profile)
                try:
                    messages,tools = initial_request(session,'build',question,Conversation(),config)
                    request = ai_provider.build_request(config,key,messages,tools)
                    row = dict(case=name, repeat=repeat+1, profile=profile, project=digest,
                               model=config['model'], effort=config['effort'], provider=config['provider'],
                               initial_bytes=len(request.data), total_tokens=None, static_pass=None,
                               syntax_pass=None, game_pass=None, repairs=0, evidence='')
                    if live:
                        trial(row,session,messages,tools,config,key,folder)
                    yield row
                finally:
                    session.close()


def summarize(rows):
    result = {}
    for profile in sorted({r['profile'] for r in rows}):
        group = [r for r in rows if r['profile']==profile]
        complete = all(r['total_tokens'] is not None for r in group)
        total = sum(r['total_tokens'] for r in group) if complete else None
        data = dict(n=len(group), total_tokens=total,
                    initial_bytes=sum(r.get('initial_bytes',0) for r in group))
        for field in ('static_pass','game_pass'):
            count = sum(r[field] is True for r in group)
            known = all(r[field] is not None for r in group)
            data[field] = count if known else None
            data['tokens_per_'+field] = total/count if complete and count and known else None
        result[profile] = data
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--live',action='store_true',help='Send 24+ billable trials via the saved editor profile.')
    parser.add_argument('--repeat',type=int,default=1)
    parser.add_argument('--output',type=Path,help='A new directory for records and live draft files.')
    parser.add_argument('--report',type=Path,help='Recalculate a completed JSONL file, offline.')
    args = parser.parse_args()
    if args.report:
        rows = [json.loads(line) for line in args.report.read_text(encoding='utf8').splitlines() if line]
    else:
        if args.repeat < 1 or (args.live and not args.output):
            parser.error('Use a positive repeat count and a new --output directory for live trials.')
        config = None
        if args.live:
            from PySide6.QtCore import QSettings
            config = ai_provider.load_config(QSettings('VScript Visual Maker','L4D2 Visual VScript'))
            if not config['supports_tools'] or not config.get('tools_verified'):
                parser.error('Test the connection in AI settings, then save a tool-capable model.')
        if args.output:
            args.output.mkdir(parents=True,exist_ok=False)
        rows = []
        for row in compare(args.repeat,live=config,folder=args.output):
            rows.append(row)
            if args.output:
                with (args.output/'trials.jsonl').open('a',encoding='utf8') as stream:
                    print(compact(row),file=stream)
    print(json.dumps(summarize(rows),indent=2))


if __name__=='__main__':
    main()
