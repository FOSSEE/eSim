"""A schematic is a function.

Call eSim's twin-T notch filter like a NumPy function: a thousand sets of
part values in, a thousand responses out, from one call.  Then ask
how many of a thousand real builds would still remove the mains hum.

Run it with the Python that runs eSim, from eSim's ``src`` folder::

    python ../Examples/Twin_T_Notch/as_a_function.py
"""
import os
import sys

import numpy as np
from scipy.stats import qmc

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, '..', '..', 'src'))
from designLab import Circuit, Sweep  # noqa: E402

notch = Circuit.from_netlist(
    os.path.join(HERE, 'Twin_T_Notch.cir.out'),
    vary=['r1', 'r2', 'r3', 'c1', 'c2', 'c3'], outputs=['out'],
    reference='in')

# Resistors are 1 % parts, capacitors 5 %.
tolerance = np.array([0.05 if name.startswith('c') else 0.01
                      for name in notch.names])

# 1,024 builds: every part somewhere within its tolerance.  A Sobol
# sequence covers the possibilities more evenly than plain random draws.
unit = qmc.Sobol(len(notch.names), seed=0).random_base2(10)
builds = notch.nominal * (1 + tolerance * (2 * unit - 1))

# One call.  hum[i] is the most hum build i lets through, 49.5 to 50.5 Hz.
response = notch.evaluate(builds, Sweep(49.5, 50.5, 3))
hum = response.magnitude_db().max(axis=1)
notch.close()

print('%d builds simulated in %.1f s' % (len(hum), response.elapsed))
print('%.0f%% of them keep the hum below -20 dB'
      % (100 * np.mean(hum <= -20)))
