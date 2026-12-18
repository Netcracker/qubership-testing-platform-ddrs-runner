# Convert the project dictionaries to the Seagull format with a script

## Status

Proposed

#### Date

#### Owner

kagw95

#### Participants and approvers

kagw95

#### Related ADRs

[0001](0001-run-seagull-from-patched-fork-in-docker.md)

## Context

Seagull reads AVP and command definitions from a dictionary in its own XML format. A project that we test keeps its
Diameter dictionaries in another format, in a folder of AVP dictionaries and command dictionaries with XSD schemas. The
project generates and uses them. Seagull cannot read them: every file fails with a syntax error
(see [the format comparison](../../dictionary/investigation/format-comparison.md)).

The dictionaries that ship with Seagull cover less than a charging test needs, and some of their definitions are wrong.
In `base_ro.xml`, three AVPs have code 456 and `Used-Service-Unit` has the code that RFC 4006 gives to
`Requested-Service-Unit`; a name has a trailing space (see
[the comparison](../../dictionary/investigation/comparison-with-seagull-dictionaries.md)). The project dictionaries are
not reliable either: they contain AVP names defined twice with different identities, one code with two names, and four
files that do not meet their own schema (see
[the conversion findings](../../dictionary/investigation/conversion-findings.md) and
[the XSD validation](../../dictionary/investigation/xsd-validation.md)).

Options:

| Option | Notes |
| --- | --- |
| A. Edit a shipped Seagull dictionary by hand | Works for a few AVPs. It copies the mistakes of the shipped file and the work repeats whenever the project dictionary changes |
| B. Make Seagull read the project format | Needs changes in the C++ sources of a program that has not been developed since 2013, and a rebuild of the fork |
| C. Convert the project dictionaries with a script | Seagull stays unchanged. The conversion is repeatable and can report what looks wrong |
| D. Use only the shipped dictionaries | Nothing to maintain. The AVPs of the project that the shipped files lack cannot be used, and the wrong codes are sent |

## Decision

We will convert the project's AVP dictionaries to the Seagull format with the script `dict2seagull.py` of the agent
package `seagull-diameter-scenarios`. We will keep the sources, the results, a validator, and our findings in the
`dictionary` folder of this repository.

The script follows these rules:

- Each AVP keeps its code and vendor. The flags come from the project's attributes: V from `vendor-specific`, M from
  `mandatory`, P from `protected`.
- Every type becomes one of the six types that the shipped Seagull dictionaries define.
- Each dictionary is merged with the base protocol. Further merges are made on request.
- The vendor prefix `TGPP-` becomes `3GPP-`, the name the specifications and Seagull scenarios use.
- An AVP name that is defined a second time with another vendor or code is written under the name
  `<name>-v<vendor>c<code>`, and the report says so.
- Whatever looks inconsistent in the sources is reported and not corrected.

### Justification

- Option C is the only one that keeps up with the project dictionary without a manual step and without a change to
  Seagull. Rerunning the script is the whole update.
- Option A repeats the problem of the shipped dictionaries: a person copies definitions and makes mistakes that nothing
  detects. The script derives every flag and code from the source.
- Option B is a larger and riskier change than the problem needs, in code that has no maintainer.
- Option D cannot send the AVPs that the tests need, and it sends wrong codes for four Credit-Control AVPs.
- Reporting instead of correcting keeps the decision with the people who own the dictionary. The script cannot tell
  which of two names for an AVP is the intended one.

## Consequences

- The conversion drops the multiplicity of AVPs in commands, the values of enumerations (kept as comments), and the
  members of groups (kept as comments). Seagull then cannot check that a message is complete.
- The converted files are generated and committed. They go out of date when a source or the script changes, and a
  person has to rerun `convert.sh` or `convert.cmd`.
- The rules above are our reading of the project format, not a specification of it. The flags, the type mapping, and
  the renamed names were checked by loading the result in Seagull and completing one Credit-Control exchange with a stub
  OCS (`dictionary/converter/check-converted.sh`). None of it was checked against a real OCS.
- A scenario written for another dictionary may use names that the converted one does not have. The script's
  `--rename` option maps them.
- Only part of the project's files is stored here. Files that carry a notice restricting their distribution are not
  committed, in any form, and their findings are described in words. The conversion therefore runs on the stored subset;
  the full folder gives the same result for the files that are stored.
- The repository gains Python and Java files that its linters check, and large generated XML files that they skip.
