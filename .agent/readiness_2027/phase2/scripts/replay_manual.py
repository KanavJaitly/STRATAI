import sys; sys.path.insert(0,'/path/to/STRATAI')
import scripts.phase11_replay as p
from workspaces.live_draft import build_setup
R=dict(n_alliances=8,picks_per_alliance=2,declined_team_may_be_picked_later=False,declined_team_may_become_captain=True,captain_may_accept_higher_alliance=True,backup_robots=True)
p._setup=lambda db,e:build_setup(db,e,manual_rules=R,actor='phase11_replay')
sys.exit(p.main())
