"""Explicit native local test mode; never a production/Worker source toggle.

Does not seed or import question tables, alter existing balances, or approve a
commercial play policy. It supplies separate synthetic providers in memory.
Group games also support phone access through private LAN IPs on these ports.
"""
from http.server import HTTPServer
from ipaddress import ip_address, ip_network
from urllib.parse import urlsplit
from . import platform_api as api
from .group_games import GroupGames
from .group_game_bots import BotGroupGames


class LocalTestGroupGames(BotGroupGames):
    def enabled(self):
        return self.source.qa_only is True

    def catalogue(self, grade):
        value=super().catalogue(grade)
        return {**value,'localTest':True,'sourceStatus':'local-test','policyStatus':'pending-commercial',
                'notice':'Bộ câu test riêng · Chưa duyệt học liệu để dùng chính thức.',
                'limitsNotice':'Chế độ thử cục bộ chưa áp chính sách lượt chơi chung cho ba game.'}


class NativeLocalTestGames:
    def __init__(self,external_ports):
        ports=frozenset(external_ports)
        if not ports or len(ports)>4 or any(type(p) is not int or not 1024<=p<=65535 for p in ports):
            raise ValueError('Explicit native localhost external ports required')
        self.external_ports=ports
        # These fixture modules remain excluded from Worker production bundles.
        from .arena_qa_source import ArenaQAQuestionSource,ArenaBotQAQuestionSource
        from .group_games_qa import synthetic_source
        self.arena=ArenaQAQuestionSource();self.bot=ArenaBotQAQuestionSource()
        self.group_games=LocalTestGroupGames(synthetic_source())

    def allowed(self,handler,*,group_games=False):
        # Phone testing shares the group-game source and durable claims only.
        # Duel/other pilot callers retain their existing loopback-only gate.
        server=handler.server
        if not isinstance(server,HTTPServer) or getattr(server,'native_python_backend',False) is not True:
            return False
        if getattr(server,'local_test_games',None) is not self:
            return False
        try:
            host=urlsplit('//'+handler.headers.get('Host',''))
            if host.username or host.password or host.path or host.query or host.fragment:
                return False
            loopback=host.hostname in ('localhost','127.0.0.1','::1')
            lan=False
            if group_games and not loopback:
                address=ip_address(host.hostname or '')
                lan=any(address in ip_network(network) for network in ('10.0.0.0/8','172.16.0.0/12','192.168.0.0/16'))
            if not (loopback or lan) or host.port not in self.external_ports:
                return False
            public=api.public_origin()
            if public and urlsplit(public).hostname not in ('localhost','127.0.0.1','::1'):
                return False
        except (ValueError,AttributeError):
            return False
        return True

    def metadata(self,kind):
        source=self.bot if kind=='bot' else self.arena
        if getattr(self,'curriculum_samples',False):
            return {**source.metadata(),'qaOnly':False,'localTest':True,'status':'local-sample','sample':True,
                    'label':'Mẫu tự biên soạn · câu Free đúng lớp · chờ giáo viên duyệt',
                    'policyStatus':'existing-game-limits-unchanged'}
        label=('Luyện với bot · Dữ liệu test cục bộ · Không tính kinh nghiệm/xếp hạng' if kind=='bot'
               else 'Bộ câu test riêng cho Đấu trí · Thử cục bộ · Chưa duyệt học liệu')
        return {**source.metadata(),'qaOnly':False,'localTest':True,'status':'local-test','label':label,
                'policyStatus':'existing-duel-limits-unchanged' if kind=='pvp' else 'existing-bot-limits-unchanged'}
