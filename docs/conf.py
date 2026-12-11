project = 'Engineering as Code POC'

extensions = [
    'sphinx_needs',
    'sphinxcontrib.plantuml',
    'sphinx.ext.graphviz'
]

html_theme = 'sphinx_rtd_theme'

# PlantUML Configuration
plantuml = 'plantuml'
plantuml_output_format = 'svg'

needs_types = [
    {
        'directive': 'req',
        'title': 'Requirement',
        'prefix': 'REQ_',
        'color': '#BFD8D2',
        'style': 'node'
    },
    {
        'directive': 'arch',
        'title': 'Architecture',
        'prefix': 'ARCH_',
        'color': '#D6EAF8',
        'style': 'node'
    },
    {
        'directive': 'spec',
        'title': 'Specification',
        'prefix': 'SPEC_',
        'color': '#FEDCD2',
        'style': 'node'
    },
    {
        'directive': 'test',
        'title': 'Test Case',
        'prefix': 'TEST_',
        'color': '#DF744A',
        'style': 'node'
    }
]

# Custom HTML styling
html_static_path = ['_static']
html_css_files = ['custom.css']
