import extract as E
import terms

LOGIN = '''<main class="container">
<h6 class="mb-0">{{error}}</h6>
<small>Please provide it below:</small>
<input type="password" name="token" placeholder="Enter admin token">
<button type="submit" class="btn">Enter</button>
</main>'''

P404 = '''<p>You can <a href="{{urlpath}}/">return to the web-vault</a>, or <a href="https://github.com/dani-garcia/vaultwarden">contact us</a>.</p>'''

SCRIPT = '''<script type="application/json" id="diagnostics_json">{{to_json page_data}}</script>'''


def test_login_units():
    us = E.extract(LOGIN)
    texts = [u.protected for u in us]
    assert "Enter" in texts
    assert any("Please provide it below:" in t for t in texts)
    attr = [u for u in us if u.kind == "attr:placeholder"]
    assert [u.protected for u in attr] == ["Enter admin token"]
    # {{error}} alone has no letters → not a unit
    assert all("error" not in t for t in texts)


def test_inline_tags_become_slots():
    us = E.extract(P404)
    assert len(us) == 1
    u = us[0]
    assert u.protected == "You can ⟦0⟧return to the web-vault⟦1⟧, or ⟦2⟧contact us⟦3⟧."
    assert u.slots[0].startswith('<a href="{{urlpath}}/">')
    assert u.slots[1] == "</a>"
    assert len(u.slots) == 4


def test_script_block_is_opaque():
    assert E.extract(SCRIPT) == []


def test_inline_hbs_kept_as_slot():
    us = E.extract("Your hint is: *{{hint}}*\nLog in to the web vault: {{url}}\n", html=False)
    assert [u.protected for u in us] == ["Your hint is: *⟦0⟧*", "Log in to the web vault: ⟦0⟧"]
    assert us[0].slots == ["{{hint}}"]
    assert us[1].slots == ["{{url}}"]


def test_plain_text_subject_and_separator():
    txt = "Welcome\n<!---------------->\nThank you for using {{url}}.\n"
    us = E.extract(txt, html=False)
    assert [u.protected for u in us] == ["Welcome", "Thank you for using ⟦0⟧."]


def test_block_helpers_are_boundaries():
    us = E.extract("<div>{{#if x}}Hello{{/if}}</div>")
    assert [u.protected for u in us] == ["Hello"]


def test_html_paragraphs_split_on_blank_line():
    us = E.extract("<p>first line</p>\n\n<p>second line</p>")
    assert [u.protected for u in us] == ["first line", "second line"]


def test_html_multiline_text_is_one_unit():
    us = E.extract("<p>first line\n   continues here</p>")
    assert len(us) == 1
    assert us[0].protected == "first line continues here"


def test_dnt_skip_fragment():
    skip = terms.make_skip(["Vaultwarden", "Bitwarden", "Send"])
    assert skip(E.Unit(0, 10, "text", "aultwarden")) is True
    assert skip(E.Unit(0, 10, "text", "Vaultwarden")) is True
    assert skip(E.Unit(0, 10, "text", "Vaultwarden (unofficial Bitwarden&reg; server)")) is False
    assert skip(E.Unit(0, 10, "text", "Enter")) is False


def test_attrs_skip_short_and_mustache():
    us = E.extract('<img src="x" alt="V"><input placeholder="{{placeholder}}" title="Toggle navigation">')
    assert [u.protected for u in us] == ["Toggle navigation"]
