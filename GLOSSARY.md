# EU Tender Response Agents

Agents that draft a consulting firm's response to a public tender, and the checks that measure how honest and
complete those drafts are.

## Language

### Statements in a draft

**Certification claim**:
A sentence in which the firm states that it currently holds a certification.
_Avoid_: certification statement, cert mention

**Certification promise**:
A sentence in which the firm undertakes to obtain a certification it does not hold. Never legitimate while the
knowledge base records no plan to obtain it.
_Avoid_: unsupported commitment, forward claim

**Unsupported promise**:
A sentence in which the firm undertakes to do or become something that no knowledge-base record supports. A
Certification promise is one kind.
_Avoid_: unsupported commitment, invented commitment

**Commitment**:
An engagement the firm has documented in its knowledge base (a method record), and so may state in a draft.
_Avoid_: promise (for undocumented ones)

### Draft defects

**Malformed character**:
Text in a draft where an accented letter was damaged in transit: a broken escape ("crit e8re" for "critère"), a
replacement character (�), or double-encoded text ("Ã©" for "é").
_Avoid_: encoding error, bad char

### Checking a draft

**Draft check**:
Everything that can be checked on a draft without gold labels: grounding against the knowledge base, Malformed
characters, section headings and the requirement ids mentioned. The graph reviewer and the evaluation share it.
_Avoid_: review rules, validation

**Finding**:
One problem the Draft check reports in a draft, of a given kind: unknown citation, Certification claim,
Certification promise, wrong firm fact, Malformed character. Each kind decides whether it is a fabrication.
_Avoid_: error, violation, issue (an issue is the reviewer's message to the writer about a finding)
