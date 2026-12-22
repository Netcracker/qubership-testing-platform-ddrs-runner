<?xml version="1.0" encoding="ISO-8859-1" ?>
<scenario>

<counter>
    <counterdef name="HbH-counter" init="1000"></counterdef>
    <counterdef name="EtE-counter" init="2000"></counterdef>
    <counterdef name="session-counter" init="0"></counterdef>
</counter>

<init>
    <send channel="channel-1">
        <command name="CER">
            <avp name="Origin-Host" value="seagull.qubership.org"></avp>
            <avp name="Origin-Realm" value="qubership.org"></avp>
            <avp name="Host-IP-Address" value="0x00017F000001"></avp>
            <avp name="Vendor-Id" value="10415"></avp>
            <avp name="Product-Name" value="Example 4G Voice Client"></avp>
            <avp name="Supported-Vendor-Id" value="10415"></avp>
            <avp name="Vendor-Specific-Application-Id">
                <avp name="Vendor-Id" value="10415"></avp>
                <avp name="Auth-Application-Id" value="4"></avp>
            </avp>
            <avp name="Auth-Application-Id" value="4"></avp>
            <avp name="Firmware-Revision" value="1"></avp>
        </command>
    </send>

    <receive channel="channel-1">
        <command name="CEA">
        </command>
    </receive>
</init>

<!-- Peer Device-Watchdog is answered here (behaviour="ignore").
     Modelled on the working reference scenario tmp/scenario_du_DATA.xml. -->
<default behaviour="ignore">
    <receive channel="channel-1">
        <command name="DWR">
            <avp name="Origin-Host" value="cube.qubership.org"></avp>
            <avp name="Origin-Realm" value="qubership.org"></avp>
        </command>
        <action>
            <store name="VAR_HbH" entity="HbH-id"></store>
            <store name="VAR_E2E" entity="EtE-id"></store>
        </action>
    </receive>

    <send channel="channel-1">
        <action>
            <restore name="VAR_HbH" entity="HbH-id"></restore>
            <restore name="VAR_E2E" entity="EtE-id"></restore>
        </action>
        <command name="DWA">
            <avp name="Origin-Host" value="seagull.qubership.org"></avp>
            <avp name="Origin-Realm" value="qubership.org"></avp>
            <avp name="Result-Code" value="2001"></avp>
        </command>
    </send>
</default>

<abort>
    <send channel="channel-1">
        <action>
            <log format="ABORTED"></log>
        </action>
        <command name="DWA">
            <avp name="Origin-Host" value="seagull.qubership.org"></avp>
            <avp name="Origin-Realm" value="qubership.org"></avp>
            <avp name="Result-Code" value="2001"></avp>
        </command>
    </send>
</abort>

<!-- Traffic -->
<traffic>

    <send channel="channel-1">
        <action>
            <inc-counter name="session-counter"></inc-counter>
            <inc-counter name="HbH-counter"></inc-counter>
            <inc-counter name="EtE-counter"></inc-counter>
            <set-value name="Session-Id" format="@@SESSION_ID@@"></set-value>
            <set-value name="HbH-id" format="$(HbH-counter)"></set-value>
            <set-value name="EtE-id" format="$(EtE-counter)"></set-value>
            <store name="VAR_SESSION_ID" entity="Session-Id"></store>
            <log format="CCR-I $(VAR_SESSION_ID)"></log>
        </action>
        <command name="CCR">
        <avp name="Session-Id" value="value_is_replaced"></avp>
        <avp name="Origin-Host" value="seagull.qubership.org"></avp>
        <avp name="Origin-Realm" value="qubership.org"></avp>
        <avp name="Destination-Realm" value="qubership.org"></avp>
        <avp name="Auth-Application-Id" value="4"></avp>
        <avp name="Service-Context-Id" value="32260@3gpp.org"></avp>
        <avp name="CC-Request-Type" value="1"></avp>
        <avp name="CC-Request-Number" value="0"></avp>
        <avp name="Destination-Host" value="@@DESTINATION_HOST@@"></avp>
        <avp name="User-Name" value="@@USER_NAME@@"></avp>
        <avp name="Origin-State-Id" value="3785734572"></avp>
        <avp name="Event-Timestamp" value="@@EVENT_TS_I@@"></avp>
        <avp name="Subscription-Id">
            <avp name="Subscription-Id-Type" value="0"></avp>
            <avp name="Subscription-Id-Data" value="@@MSISDN@@"></avp>
        </avp>
        <avp name="Subscription-Id">
            <avp name="Subscription-Id-Type" value="1"></avp>
            <avp name="Subscription-Id-Data" value="@@IMSI@@"></avp>
        </avp>
        <avp name="Service-Parameter-Info">
            <avp name="Service-Parameter-Type" value="0"></avp>
            <avp name="Service-Parameter-Value" value="@@SERVICE_PARAMETER_VALUE@@"></avp>
        </avp>
        <avp name="Multiple-Services-Indicator" value="1"></avp>
        <avp name="CS-Service-Info">
            <avp name="Calling-Party-Number" value="@@CALLING_PARTY@@"></avp>
            <avp name="Called-Party-Number" value="@@CALLED_PARTY@@"></avp>
            <avp name="TGPP-User-Location-Info" value="@@USER_LOCATION_INFO@@"></avp>
            <avp name="Call-Reference-Number" value="0x30f5274a21"></avp>
            <avp name="MSC-Address" value="@@MSC_NUMBER@@"></avp>
            <avp name="TGPP-MS-TimeZone" value="0x2100"></avp>
            <avp name="Location-Number" value="@@MSC_NUMBER@@"></avp>
            <avp name="VLR-Number" value="@@MSC_NUMBER@@"></avp>
        </avp>
        <avp name="Multiple-Services-Credit-Control">
            <avp name="Service-Identifier" value="0"></avp>
        </avp>
        </command>
        <action>
            <start-timer></start-timer>
        </action>
    </send>

    <receive channel="channel-1">
        <action>
            <stop-timer></stop-timer>
        </action>
        <command name="CCA">
        <avp name="Result-Code" value="2001"></avp>
        </command>
        <action>
            <check-value name="Result-Code" behaviour="error"></check-value>
            <log format="DDRS_CCA_I_OK"></log>
        </action>
    </receive>

    <send channel="channel-1">
        <action>

            <inc-counter name="HbH-counter"></inc-counter>
            <inc-counter name="EtE-counter"></inc-counter>
            <set-value name="Session-Id" format="@@SESSION_ID@@"></set-value>
            <set-value name="HbH-id" format="$(HbH-counter)"></set-value>
            <set-value name="EtE-id" format="$(EtE-counter)"></set-value>
            <store name="VAR_SESSION_ID" entity="Session-Id"></store>
            <log format="CCR-U $(VAR_SESSION_ID)"></log>
        </action>
        <command name="CCR">
        <avp name="Session-Id" value="value_is_replaced"></avp>
        <avp name="Origin-Host" value="seagull.qubership.org"></avp>
        <avp name="Origin-Realm" value="qubership.org"></avp>
        <avp name="Destination-Realm" value="qubership.org"></avp>
        <avp name="Auth-Application-Id" value="4"></avp>
        <avp name="Service-Context-Id" value="32260@3gpp.org"></avp>
        <avp name="CC-Request-Type" value="2"></avp>
        <avp name="CC-Request-Number" value="1"></avp>
        <avp name="Destination-Host" value="@@DESTINATION_HOST@@"></avp>
        <avp name="User-Name" value="@@USER_NAME@@"></avp>
        <avp name="Origin-State-Id" value="3785734572"></avp>
        <avp name="Event-Timestamp" value="@@EVENT_TS_U@@"></avp>
        <avp name="Subscription-Id">
            <avp name="Subscription-Id-Type" value="0"></avp>
            <avp name="Subscription-Id-Data" value="@@MSISDN@@"></avp>
        </avp>
        <avp name="Subscription-Id">
            <avp name="Subscription-Id-Type" value="1"></avp>
            <avp name="Subscription-Id-Data" value="@@IMSI@@"></avp>
        </avp>
        <avp name="Service-Parameter-Info">
            <avp name="Service-Parameter-Type" value="0"></avp>
            <avp name="Service-Parameter-Value" value="@@SERVICE_PARAMETER_VALUE@@"></avp>
        </avp>
        <avp name="Multiple-Services-Indicator" value="1"></avp>
        <avp name="CS-Service-Info">
            <avp name="Calling-Party-Number" value="@@CALLING_PARTY@@"></avp>
            <avp name="Called-Party-Number" value="@@CALLED_PARTY@@"></avp>
            <avp name="TGPP-User-Location-Info" value="@@USER_LOCATION_INFO@@"></avp>
            <avp name="Call-Reference-Number" value="0x30f5274a21"></avp>
            <avp name="MSC-Address" value="@@MSC_NUMBER@@"></avp>
            <avp name="TGPP-MS-TimeZone" value="0x2100"></avp>
            <avp name="Location-Number" value="@@MSC_NUMBER@@"></avp>
            <avp name="VLR-Number" value="@@MSC_NUMBER@@"></avp>
        </avp>
        <avp name="Multiple-Services-Credit-Control">
            <avp name="Service-Identifier" value="0"></avp>
        </avp>
        </command>
        <action>
            <start-timer></start-timer>
        </action>
    </send>

    <receive channel="channel-1">
        <action>
            <stop-timer></stop-timer>
        </action>
        <command name="CCA">
        <avp name="Result-Code" value="2001"></avp>
        </command>
        <action>
            <check-value name="Result-Code" behaviour="error"></check-value>
            <log format="DDRS_CCA_U_OK"></log>
        </action>
    </receive>

    <send channel="channel-1">
        <action>

            <inc-counter name="HbH-counter"></inc-counter>
            <inc-counter name="EtE-counter"></inc-counter>
            <set-value name="Session-Id" format="@@SESSION_ID@@"></set-value>
            <set-value name="HbH-id" format="$(HbH-counter)"></set-value>
            <set-value name="EtE-id" format="$(EtE-counter)"></set-value>
            <store name="VAR_SESSION_ID" entity="Session-Id"></store>
            <log format="CCR-T $(VAR_SESSION_ID)"></log>
        </action>
        <command name="CCR">
        <avp name="Session-Id" value="value_is_replaced"></avp>
        <avp name="Origin-Host" value="seagull.qubership.org"></avp>
        <avp name="Origin-Realm" value="qubership.org"></avp>
        <avp name="Destination-Realm" value="qubership.org"></avp>
        <avp name="Auth-Application-Id" value="4"></avp>
        <avp name="Service-Context-Id" value="32260@3gpp.org"></avp>
        <avp name="CC-Request-Type" value="3"></avp>
        <avp name="CC-Request-Number" value="2"></avp>
        <avp name="Destination-Host" value="@@DESTINATION_HOST@@"></avp>
        <avp name="User-Name" value="@@USER_NAME@@"></avp>
        <avp name="Origin-State-Id" value="3785734572"></avp>
        <avp name="Event-Timestamp" value="@@EVENT_TS_T@@"></avp>
        <avp name="Subscription-Id">
            <avp name="Subscription-Id-Type" value="0"></avp>
            <avp name="Subscription-Id-Data" value="@@MSISDN@@"></avp>
        </avp>
        <avp name="Subscription-Id">
            <avp name="Subscription-Id-Type" value="1"></avp>
            <avp name="Subscription-Id-Data" value="@@IMSI@@"></avp>
        </avp>
        <avp name="Service-Parameter-Info">
            <avp name="Service-Parameter-Type" value="0"></avp>
            <avp name="Service-Parameter-Value" value="@@SERVICE_PARAMETER_VALUE@@"></avp>
        </avp>
        <avp name="Multiple-Services-Indicator" value="1"></avp>        <avp name="Termination-Cause" value="1"></avp>
        <avp name="CS-Service-Info">
            <avp name="Calling-Party-Number" value="@@CALLING_PARTY@@"></avp>
            <avp name="Called-Party-Number" value="@@CALLED_PARTY@@"></avp>
            <avp name="TGPP-User-Location-Info" value="@@USER_LOCATION_INFO@@"></avp>
            <avp name="Call-Reference-Number" value="0x30f5274a21"></avp>
            <avp name="MSC-Address" value="@@MSC_NUMBER@@"></avp>
            <avp name="TGPP-MS-TimeZone" value="0x2100"></avp>
            <avp name="Location-Number" value="@@MSC_NUMBER@@"></avp>
            <avp name="VLR-Number" value="@@MSC_NUMBER@@"></avp>
            <avp name="CS-Cause-Code" value="0"></avp>
        </avp>
        <avp name="Multiple-Services-Credit-Control">
            <avp name="Service-Identifier" value="0"></avp>
            <avp name="Used-Service-Unit">
                <avp name="CC-Time" value="@@CC_TIME@@"></avp>
            </avp>
            <avp name="Reporting-Reason" value="2"></avp>
        </avp>
        </command>
        <action>
            <start-timer></start-timer>
        </action>
    </send>

    <receive channel="channel-1">
        <action>
            <stop-timer></stop-timer>
        </action>
        <command name="CCA">
        <avp name="Result-Code" value="2001"></avp>
        </command>
        <action>
            <check-value name="Result-Code" behaviour="error"></check-value>
            <log format="DDRS_LTE_SESSION_COMPLETE $(VAR_SESSION_ID)"></log>
        </action>
    </receive>
</traffic>

</scenario>
