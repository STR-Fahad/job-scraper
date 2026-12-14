from .arbeitnow import ArbeitnowCollector
from .ashby import AshbyCollector
from .djangojobs import DjangoJobsCollector
from .fourdayweek import FourDayWeekCollector
from .greenhouse import GreenhouseCollector
from .himalayas import HimalayasCollector
from .jobicy import JobicyCollector
from .lever import LeverCollector
from .pythonjobs import PythonJobsCollector
from .railsjobs import RailsJobsCollector
from .realworkfromanywhere import RealWorkFromAnywhereCollector
from .remotefirstjobs import RemoteFirstJobsCollector
from .remotejobs import RemoteJobsCollector
from .remoteok import RemoteOkCollector
from .remoteyeah import RemoteYeahCollector
from .remotive import RemotiveCollector
from .weworkremotely import WeWorkRemotelyCollector
from .workingnomads import WorkingNomadsCollector

COLLECTORS = {
    "himalayas": HimalayasCollector,
    "greenhouse": GreenhouseCollector,
    "ashby": AshbyCollector,
    "lever": LeverCollector,
    "remotive": RemotiveCollector,
    "arbeitnow": ArbeitnowCollector,
    "jobicy": JobicyCollector,
    "remoteok": RemoteOkCollector,
    "workingnomads": WorkingNomadsCollector,
    "weworkremotely": WeWorkRemotelyCollector,
    "fourdayweek": FourDayWeekCollector,
    "remotefirstjobs": RemoteFirstJobsCollector,
    "realworkfromanywhere": RealWorkFromAnywhereCollector,
    "remotejobs": RemoteJobsCollector,
    "railsjobs": RailsJobsCollector,
    "pythonjobs": PythonJobsCollector,
    "djangojobs": DjangoJobsCollector,
    "remoteyeah": RemoteYeahCollector,
}
