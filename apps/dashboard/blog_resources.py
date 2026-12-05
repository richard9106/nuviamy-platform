"""Original operational handouts. No patient data or remotely processed inputs."""

RESOURCES = {
    "private-practice-checklist-for-therapists": {
        "title": "First-session practice checklist",
        "intro": "Rehearse the work around a first appointment with a fictional client. Assign each action an owner before using the workflow with real records.",
        "sections": [
            (
                "Prepare the workspace",
                [
                    "Confirm the practice time zone, working hours, session length and booking contact.",
                    "Review applicable practice agreements and decide who can access scheduling, forms, notes and billing.",
                    "Confirm your own professional, privacy and retention requirements with the appropriate advisers.",
                ],
            ),
            (
                "Prepare the first appointment",
                [
                    "Create a fictional client and assign the correct clinician.",
                    "Send a test portal invitation to an address you control. Check it in a separate browser session.",
                    "Assign a sample intake form. Confirm who sends it, who reviews it and how to help a client who needs another format.",
                ],
            ),
            (
                "Meet and follow up",
                [
                    "Book a fictional appointment. Compare date, time zone and meeting instructions on both sides.",
                    "Find the completed test form and create a draft note linked to the appointment.",
                    "Review a draft invoice. Use a test payment environment for any payment rehearsal.",
                ],
            ),
            (
                "Hand-off check",
                [
                    "Ask another authorized staff member to find the next action without your help.",
                    "Record one confusing step, its owner and the change to test next.",
                    "Repeat the affected step after changes to your software or team.",
                ],
            ),
        ],
        "closing": "Use this as an operational checklist, not a substitute for clinical, licensing, tax or legal review.",
    },
    "therapy-progress-note-template": {
        "title": "Therapy progress note organization outline",
        "intro": "A blank organization aid for a qualified clinician to adapt to their practice. It is not a validated clinical template, risk assessment or guarantee of payer acceptance.",
        "sections": [
            (
                "Session reference",
                [
                    "Client record reference: __________________________",
                    "Appointment date/time and author: __________________________",
                    "Session format and other required contextual details: __________________________",
                ],
            ),
            (
                "Session focus and sources",
                [
                    "Relevant goal or topic addressed: __________________________",
                    "Client-reported information, identified as reported: __________________________",
                    "Clinician observations and work performed, identified separately: __________________________",
                ],
            ),
            (
                "Progress and follow-up",
                [
                    "Clinician-authored account of progress relevant to the session: __________________________",
                    "Agreed follow-up and next review: __________________________",
                    "Other clinically required content identified by the treating professional: __________________________",
                ],
            ),
            (
                "Before finalizing",
                [
                    "Verify client, appointment, author and factual accuracy.",
                    "Check the applicable professional, recordkeeping and payer requirements.",
                    "Use the authorized review/signing process; preserve signed originals and use amendments for later corrections.",
                ],
            ),
        ],
        "closing": "Do not enter patient details into a public webpage or general support email. Complete records only in an authorized system. This outline does not cover separately maintained psychotherapy notes.",
    },
    "therapy-intake-checklist": {
        "title": "Before-the-first-session intake checklist",
        "intro": "A practical hand-off between the booking contact, client and clinician. Adapt the list to your approved practice workflow.",
        "sections": [
            (
                "Practice: send",
                [
                    "Verify the intended recipient and any representative authority.",
                    "Send a portal invitation through your approved workflow.",
                    "Assign only the forms required for this client and explain the requested return date.",
                    "Include the appointment time zone, location/join instructions and a contact for help.",
                ],
            ),
            (
                "Client: check",
                [
                    "Can the intended recipient open the invitation?",
                    "Can they find the assigned forms and understand how to submit them?",
                    "Is a different accessible format or assistance needed?",
                ],
            ),
            (
                "Practice: review",
                [
                    "Distinguish waiting for client, ready to review and reviewed.",
                    "Assign a clinician to review submitted answers; receipt alone is not clinical review.",
                    "Follow up through the approved channel if an item is missing. Avoid clinical details in ordinary reminders.",
                ],
            ),
            (
                "Rehearse",
                [
                    "Use a fictional client and a mailbox you control.",
                    "Complete one sample form in a separate client browser session.",
                    "Confirm another authorized staff member can identify the next action.",
                ],
            ),
        ],
        "closing": "Do not send clinical answers or patient attachments to an ordinary support mailbox. Follow your practice requirements for consent, identity, minors and representatives.",
    },
    "therapy-appointment-cancellation-email-templates": {
        "title": "Appointment change message templates",
        "intro": "Adapt these short operational messages to your practice policy and approved communication channel. Bracketed items are placeholders, not actual client data.",
        "sections": [
            (
                "Client cancellation acknowledged",
                [
                    "Subject: Appointment update",
                    "Hello [preferred name], your appointment on [date] at [time and time zone] has been cancelled. To discuss another time, please [approved booking/contact instruction]. Thank you, [practice].",
                ],
            ),
            (
                "Practice needs to reschedule",
                [
                    "Subject: Appointment scheduling update",
                    "Hello [preferred name], we need to change your appointment on [date] at [time and time zone]. Please [approved contact instruction] so we can arrange another time. We are sorry for the inconvenience. [Practice].",
                ],
            ),
            (
                "A new time is proposed",
                [
                    "Subject: Please confirm an appointment time",
                    "Hello [preferred name], we can offer [date] at [time and time zone]. Please confirm through [approved channel]. This time is not confirmed until the practice acknowledges your reply. [Practice].",
                ],
            ),
            (
                "Before sending",
                [
                    "Verify the intended recipient and the final calendar status.",
                    "Apply only the cancellation policy and fees the practice has actually agreed with the client.",
                    "Keep diagnoses, clinical reasons, attachments and other unnecessary sensitive details out of routine email.",
                    "Check whether the app already sent an operational notification to avoid a confusing duplicate.",
                ],
            ),
        ],
        "closing": "These are message examples, not automated sending rules, emergency instructions or a cancellation-fee policy.",
    },
    "administrative-assistant-calendar-access-for-therapists": {
        "title": "Administrative assistant access checklist",
        "intro": "Give administrative staff their own authorized sign-in and only the access needed for the work. Do not share a clinician account or password.",
        "sections": [
            (
                "Define the task",
                [
                    "List the scheduling, contact and portal invitation tasks to delegate.",
                    "Decide who handles client questions that require a clinician.",
                    "Decide separately whether administrative billing access is needed.",
                ],
            ),
            (
                "Set up access",
                [
                    "Invite the person using the administrative assistant role.",
                    "Review the account identity, practice membership and allowed administrative functions.",
                    "Keep clinical notes and form answers with the authorized clinical team.",
                ],
            ),
            (
                "Verify with a fictional client",
                [
                    "Confirm the assistant can complete the intended booking/contact task.",
                    "Confirm clinical records and form answers remain outside the assistant workspace.",
                    "Verify optional billing access matches the owner decision.",
                    "Test the escalation path when a client needs clinical help.",
                ],
            ),
            (
                "Maintain",
                [
                    "Review permissions after a role change.",
                    "Deactivate access when the working relationship ends.",
                    "Review relevant access/audit records through the authorized management workflow.",
                ],
            ),
        ],
        "closing": "This checklist describes administrative access, not delegated clinical decision-making or a legal compliance certification.",
    },
}
