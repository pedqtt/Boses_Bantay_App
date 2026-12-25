"""The words on the pop-up guide cards of the Services App and the setup window."""

NEEDED, CHOICE, OPTIONAL = 'Required', 'Selectable', 'Optional'


def guide(title, tag, what, todo, skipped='', action=None):
    """action = (button text, action name); the window decides what the name does."""
    return {'title': title, 'tag': tag, 'what': what, 'todo': todo, 'skipped': skipped, 'action': action}


GUIDES = {
    # pages
    'page:Services': guide('Services', '', 'Programs that serve residents from this computer.',
                           'Follow the next step shown at the top.'),
    'page:AI models': guide('Models', '', 'AI models used by each feature.',
                            'Install the required models. Selectable models may be changed at any time.'),
    'page:Setup': guide('Setup', '', 'System checks and host approval.',
                        'Resolve required items, then enter the enrollment code.'),
    'page:Host details': guide('Host details', '', 'How this computer is registered.',
                               'Give the ID to your administrator when asking for help.'),
    'page:Logs': guide('Logs', OPTIONAL, 'Service activity records. Secret keys are hidden.',
                       'Review when a service fails to start. Newest entries appear last.'),
    # services
    'service:ollama': guide('Ollama', NEEDED, 'Runs the language models. Port 11434 or 11435.',
                            'Start before using the chatbot.', 'The chatbot cannot reply.'),
    'service:whisper': guide('Whisper', NEEDED, 'Converts voice recordings to text. Port 8000.',
                             'Keep running for voice reports.', 'Voice reports are unavailable.'),
    'service:api': guide('Chatbot API', NEEDED, 'Gateway for the mobile app. Port 8503.',
                         'Start after Ollama and the Barangay Bot.', 'The mobile app cannot connect.'),
    'service:ngrok': guide('Ngrok tunnel', NEEDED, 'Provides the shared public address.',
                           'Start after enrollment.', 'Residents cannot reach this computer.'),
    'service:botv2': guide('Barangay Bot', NEEDED, 'Answers from the approved documents. Port 8765.',
                           'Start after Ollama. The first start also installs its parts and takes a few minutes.', 'The chatbot cannot reply.'),
    'service:expo': guide('Expo', OPTIONAL, 'Developer server for testing the mobile app. Port 8081.',
                          'Start only during app testing.'),
    'remote': guide('Public address', OPTIONAL, 'Read-only status page of this host.',
                    'Copy the address to check this computer remotely.'),
    # models
    'search': guide('Search model', NEEDED, 'Locates relevant passages in barangay documents.',
                    'Install. The model is fixed because documents are indexed with it.',
                    'The chatbot cannot answer from documents.'),
    'answer': guide('Answer model', CHOICE, 'Composes chatbot replies.',
                    'Select "Use" on an installed model. gemma4:e4b is the tested default.'),
    'speech': guide('Speech model', CHOICE, 'Transcribes voice reports.',
                    'large-v3 is recommended with an NVIDIA card, small without one.'),
    'helper': guide('Report assistant', OPTIONAL, 'Drafts report fields and officer summaries.',
                    'No action required. The mobile app does not use it yet.'),
    # setup
    'checks': guide('System checks', NEEDED, 'Components required for hosting.',
                    'Use the button beside each item, then "Check again".'),
    'enrollment': guide('Enrollment', NEEDED, 'Staff approval for this computer.',
                        'Obtain a code from Web Admin > Services > Computers. Codes expire in 15 minutes.',
                        'The computer does not join the public address.'),
    'connection': guide('Ngrok', NEEDED, 'Service behind the public address.',
                        'Install. Enrollment supplies the token.', 'Outside devices cannot connect.'),
}
