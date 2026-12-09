System Architecture
===================

Vehicle Door Locking System Architecture
----------------------------------------

.. arch:: Vehicle Speed Sensor
   :id: ARCH_001
   :links: REQ_001

   Reads the vehicle speed signal and provides speed
   information to the Door Lock Controller.

.. arch:: Door Lock Controller
   :id: ARCH_002
   :links: REQ_001, REQ_002

   Evaluates vehicle speed and manual unlock requests
   to determine the required door locking state.

.. arch:: Door Lock Actuator
   :id: ARCH_003
   :links: REQ_001

   Executes locking commands received from the
   Door Lock Controller.

.. arch:: Manual Unlock Interface
   :id: ARCH_004
   :links: REQ_002

   Receives manual unlock requests from the driver
   and forwards them to the Door Lock Controller.
