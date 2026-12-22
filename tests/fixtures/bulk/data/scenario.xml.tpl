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
            <avp name="Product-Name" value="Example 4G Data Client"></avp>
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
        <avp name="Service-Context-Id" value="32251@3gpp.org"></avp>
        <avp name="CC-Request-Type" value="1"></avp>
        <avp name="CC-Request-Number" value="0"></avp>
        <avp name="Destination-Host" value="@@DESTINATION_HOST@@"></avp>
        <avp name="Origin-State-Id" value="3785734572"></avp>
        <avp name="Event-Timestamp" value="@@EVENT_TS_I@@"></avp>
        <avp name="Subscription-Id">
            <avp name="Subscription-Id-Type" value="0"></avp>
            <avp name="Subscription-Id-Data" value="@@MSISDN@@"></avp>
        </avp>
        <avp name="Multiple-Services-Indicator" value="1"></avp>
        <avp name="User-Equipment-Info">
            <avp name="User-Equipment-Info-Type" value="0"></avp>
            <avp name="User-Equipment-Info-Value" value="0x5317279016586710"></avp>
        </avp>
        <avp name="Service-Information">
            <avp name="PS-Information">
            <avp name="TGPP-Charging-Id" value="0x3ff08c03"></avp>
            <avp name="TGPP-Charging-Characteristics" value="0400"></avp>
            <avp name="TGPP-IMSI-MCC-MNC" value="@@MCC_MNC@@"></avp>
            <avp name="TGPP-GGSN-MCC-MNC" value="@@MCC_MNC@@"></avp>
            <avp name="TGPP-MS-TimeZone" value="2100"></avp>
            <avp name="TGPP-NSAPI" value="5"></avp>
            <avp name="TGPP-PDP-Type" value="3"></avp>
            <avp name="TGPP-RAT-Type" value="0x06"></avp>
            <avp name="TGPP-Selection-Mode" value="0"></avp>
            <avp name="TGPP-SGSN-MCC-MNC" value="@@MCC_MNC@@"></avp>
            <avp name="TGPP-User-Location-Info" value="@@USER_LOCATION_INFO@@"></avp>
            <avp name="Called-Station-Id" value="example"></avp>
            <avp name="CG-Address" value="0x00010a6a07b9"></avp>
            <avp name="GGSN-Address" value="0x00014faa3172"></avp>
            <avp name="GGSN-Address" value="0x000220010db885a3000000008a2e03707334"></avp>
            <avp name="SGSN-Address" value="@@SGSN_ADDRESS@@"></avp>
            <avp name="PDP-Address" value="0x00010a276f8b"></avp>
            <avp name="PDN-Connection-ID" value="582285631"></avp>
            <avp name="Dynamic-Address-Flag" value="1"></avp>
            <avp name="PDP-Context-Type" value="0"></avp>
            <avp name="Serving-Node-Type" value="2"></avp>
            </avp>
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
        <avp name="Service-Context-Id" value="32251@3gpp.org"></avp>
        <avp name="CC-Request-Type" value="2"></avp>
        <avp name="CC-Request-Number" value="1"></avp>
        <avp name="Destination-Host" value="@@DESTINATION_HOST@@"></avp>
        <avp name="Origin-State-Id" value="3785734572"></avp>
        <avp name="Event-Timestamp" value="@@EVENT_TS_U@@"></avp>
        <avp name="Subscription-Id">
            <avp name="Subscription-Id-Type" value="0"></avp>
            <avp name="Subscription-Id-Data" value="@@MSISDN@@"></avp>
        </avp>
        <avp name="Multiple-Services-Indicator" value="1"></avp>
        <avp name="User-Equipment-Info">
            <avp name="User-Equipment-Info-Type" value="0"></avp>
            <avp name="User-Equipment-Info-Value" value="0x5317279016586710"></avp>
        </avp>
        <avp name="Service-Information">
            <avp name="PS-Information">
            <avp name="TGPP-Charging-Id" value="0x3ff08c03"></avp>
            <avp name="TGPP-Charging-Characteristics" value="0400"></avp>
            <avp name="TGPP-IMSI-MCC-MNC" value="@@MCC_MNC@@"></avp>
            <avp name="TGPP-GGSN-MCC-MNC" value="@@MCC_MNC@@"></avp>
            <avp name="TGPP-MS-TimeZone" value="2100"></avp>
            <avp name="TGPP-NSAPI" value="5"></avp>
            <avp name="TGPP-PDP-Type" value="3"></avp>
            <avp name="TGPP-RAT-Type" value="0x06"></avp>
            <avp name="TGPP-Selection-Mode" value="0"></avp>
            <avp name="TGPP-SGSN-MCC-MNC" value="@@MCC_MNC@@"></avp>
            <avp name="TGPP-User-Location-Info" value="@@USER_LOCATION_INFO@@"></avp>
            <avp name="Called-Station-Id" value="example"></avp>
            <avp name="CG-Address" value="0x00010a6a07b9"></avp>
            <avp name="GGSN-Address" value="0x00014faa3172"></avp>
            <avp name="GGSN-Address" value="0x000220010db885a3000000008a2e03707334"></avp>
            <avp name="SGSN-Address" value="@@SGSN_ADDRESS@@"></avp>
            <avp name="PDP-Address" value="0x00010a276f8b"></avp>
            <avp name="PDN-Connection-ID" value="582285631"></avp>
            <avp name="Dynamic-Address-Flag" value="1"></avp>
            <avp name="PDP-Context-Type" value="0"></avp>
            <avp name="Serving-Node-Type" value="2"></avp>
            </avp>
        </avp>
        <avp name="Multiple-Services-Credit-Control">
            <avp name="Rating-Group" value="@@RATING_GROUP@@"></avp>
            <avp name="Requested-Service-Unit">
                <avp name="CC-Total-Octets" value="@@OCTETS_U_TOTAL@@"></avp>
                <avp name="CC-Input-Octets" value="@@OCTETS_U_INPUT@@"></avp>
                <avp name="CC-Output-Octets" value="@@OCTETS_U_OUTPUT@@"></avp>
            </avp>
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
        <avp name="Service-Context-Id" value="32251@3gpp.org"></avp>
        <avp name="CC-Request-Type" value="3"></avp>
        <avp name="CC-Request-Number" value="2"></avp>
        <avp name="Destination-Host" value="@@DESTINATION_HOST@@"></avp>
        <avp name="Origin-State-Id" value="3785734572"></avp>
        <avp name="Event-Timestamp" value="@@EVENT_TS_T@@"></avp>
        <avp name="Subscription-Id">
            <avp name="Subscription-Id-Type" value="0"></avp>
            <avp name="Subscription-Id-Data" value="@@MSISDN@@"></avp>
        </avp>
        <avp name="Multiple-Services-Indicator" value="1"></avp>        <avp name="Termination-Cause" value="1"></avp>
        <avp name="User-Equipment-Info">
            <avp name="User-Equipment-Info-Type" value="0"></avp>
            <avp name="User-Equipment-Info-Value" value="0x5317279016586710"></avp>
        </avp>
        <avp name="Service-Information">
            <avp name="PS-Information">
            <avp name="TGPP-Charging-Id" value="0x3ff08c03"></avp>
            <avp name="TGPP-Charging-Characteristics" value="0400"></avp>
            <avp name="TGPP-IMSI-MCC-MNC" value="@@MCC_MNC@@"></avp>
            <avp name="TGPP-GGSN-MCC-MNC" value="@@MCC_MNC@@"></avp>
            <avp name="TGPP-MS-TimeZone" value="2100"></avp>
            <avp name="TGPP-NSAPI" value="5"></avp>
            <avp name="TGPP-PDP-Type" value="3"></avp>
            <avp name="TGPP-RAT-Type" value="0x06"></avp>
            <avp name="TGPP-Selection-Mode" value="0"></avp>
            <avp name="TGPP-SGSN-MCC-MNC" value="@@MCC_MNC@@"></avp>
            <avp name="TGPP-User-Location-Info" value="@@USER_LOCATION_INFO@@"></avp>
            <avp name="Called-Station-Id" value="example"></avp>
            <avp name="CG-Address" value="0x00010a6a07b9"></avp>
            <avp name="GGSN-Address" value="0x00014faa3172"></avp>
            <avp name="GGSN-Address" value="0x000220010db885a3000000008a2e03707334"></avp>
            <avp name="SGSN-Address" value="@@SGSN_ADDRESS@@"></avp>
            <avp name="PDP-Address" value="0x00010a276f8b"></avp>
            <avp name="PDN-Connection-ID" value="582285631"></avp>
            <avp name="Dynamic-Address-Flag" value="1"></avp>
            <avp name="PDP-Context-Type" value="0"></avp>
            <avp name="Serving-Node-Type" value="2"></avp>
            </avp>
        </avp>
        <avp name="Multiple-Services-Credit-Control">
            <avp name="Rating-Group" value="@@RATING_GROUP@@"></avp>
            <avp name="Used-Service-Unit">
                <avp name="CC-Total-Octets" value="@@OCTETS_T_TOTAL@@"></avp>
                <avp name="CC-Input-Octets" value="@@OCTETS_T_INPUT@@"></avp>
                <avp name="CC-Output-Octets" value="@@OCTETS_T_OUTPUT@@"></avp>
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
