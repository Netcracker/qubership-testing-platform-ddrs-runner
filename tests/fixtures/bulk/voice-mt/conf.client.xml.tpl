<?xml version="1.0" encoding="ISO-8859-1"?>
<!--
  GENERATED FILE - do not edit by hand.
  Produced by generate_voice_usage.js from the JSON config.
  Target: @@DESTINATION_HOST@@:@@DESTINATION_PORT@@
  Calls:  1
-->

<configuration name="Simple IP Client Conf">

  <define entity="transport"
    name="trans-1"
    file="libtrans_ip.so"
    create_function="create_cipio_instance"
    delete_function="delete_cipio_instance"
    init-args="type=tcp">
  </define>

  <define entity="channel"
    name="channel-1"
    protocol="diameter-v1"
    transport="trans-1"
    open-args="mode=client;dest=@@DESTINATION_HOST@@:@@DESTINATION_PORT@@">
  </define>

  <define entity="traffic-param" name="call-rate" value="1"></define>
  <define entity="traffic-param" name="display-period" value="1"></define>
  <define entity="traffic-param" name="log-stat-period" value="1"></define>
  <define entity="traffic-param" name="log-stat-file" value="logs/client-stat.csv"></define>
  <define entity="traffic-param" name="call-timeout-ms" value="@@CALL_TIMEOUT_MS@@"></define>
  <define entity="traffic-param" name="display-scenario-stat" value="true"></define>
  <define entity="traffic-param" name="display-protocol-stat" value="true"></define>
  <define entity="traffic-param" name="log-protocol-stat-period" value="5"></define>
  <define entity="traffic-param" name="log-protocol-stat-name" value="all"></define>
  <define entity="traffic-param" name="log-protocol-stat-file" value="logs/client-protocol-stat.csv"></define>

  <define entity="traffic-param" name="max-send" value="200"></define>
  <define entity="traffic-param" name="max-receive" value="200"></define>
  <define entity="traffic-param" name="max-simultaneous-calls" value="2000"></define>
  <!-- Must be smaller than the smallest wait in the scenario or the event loop
       will not service incoming messages (e.g. the peer's DWR) while waiting.
       Production VOICE configs in tmp/VOICE use 10. -->
  <define entity="traffic-param" name="select-timeout-ms" value="10"></define>

  <define entity="traffic-param" name="number-calls" value="1"></define>

</configuration>
