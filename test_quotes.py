"""The quote checker is what makes a mark trustworthy, so it gets its own tests."""
import pytest

from quotes import find_quote, locate, same_sentence, verify_quote


@pytest.mark.parametrize("said, claimed", [
    ("Current is not proportional to voltage", "current is proportional to voltage"),
    ("Current is proportional to voltage", "current is not proportional to voltage"),
    ("It doesn't conduct in reverse", "it does conduct in reverse"),
    ("Resistance decreases with temperature", "resistance increases with temperature"),
    ("The barrier is about 0.7 V for silicon", "the barrier is about 0.3 V for silicon"),
    ("There are 10 of them in total", "there are 100 of them in total"),
    ("Demand is < supply here", "demand is > supply here"),
    ("A proton carries the charge here", "a photon carries the charge here"),
    ("The anode is on the left side", "the cathode is on the left side"),
    ("a != b in this case", "a = b in this case"),
])
def test_a_quote_that_changes_the_meaning_is_rejected(said, claimed):
    assert not verify_quote(claimed, said)


@pytest.mark.parametrize("said, copied", [
    ("Voltage is the push that makes charge flow.", "voltage is the PUSH that makes charge flow"),
    ("Voltage is the push that makes charge flow.", "Voltage is the push that make charge flow"),
    ("It moves the electorns along the wire", "it moves the electrons along the wire"),
    ("So the current rises and the bulb glows", "the current rises, the bulb glows"),
    ("They are linked by V = IR.", "V = IR"),
    ("They are linked by V=IR.", "V = IR"),
    ("Power is P=VI", "P = VI"),
    ("It doesn\u2019t conduct in reverse", "it doesn't conduct in reverse"),
    ("A non-linear device", "a non linear device"),
    ("Use #include <stdio.h> at the top", "use #include stdio.h at the top"),
    ("Here *p gives the value stored there", "p gives the value stored there"),
    ("மின்னோட்டம் என்பது மின்னூட்டத்தின் ஓட்டம்.", "மின்னோட்டம் என்பது மின்னூட்டத்தின் ஓட்டம்"),
    ("वोल्टेज वह धक्का है जो आवेश को चलाता है", "वोल्टेज वह धक्का है"),
    ("التيار هو تدفق الشحنة", "التيار هو تدفق الشحنة"),
    ("La corriente es el flujo de carga eléctrica", "el flujo de carga eléctrica"),
    ("电流是电荷的流动", "电荷的流动"),
])
def test_honest_quotes_pass_in_any_language(said, copied):
    assert verify_quote(copied, said)


def test_what_is_shown_is_the_learners_own_text():
    assert find_quote("it moves the electrons along the wire", "Well, it moves the electorns along THE wire.") \
        == "it moves the electorns along THE wire"


@pytest.mark.parametrize("quote", ["", "the", "V", "...", "?!", "a"])
def test_scraps_are_not_evidence(quote):
    assert not verify_quote(quote, "Voltage is the push, a V-shaped thing.")


def test_quotes_joined_with_dots_need_every_piece_in_order():
    src = "That makes a bulb non-linear: its graph curves. A normal resistor at a steady temperature is linear."
    assert verify_quote("makes a bulb non-linear ... a normal resistor at a steady temperature", src)
    assert not verify_quote("a normal resistor ... makes a bulb non-linear", src)
    assert not verify_quote("makes a bulb non-linear ... superconductors are perfect", src)
    assert not verify_quote("bulb ... linear ... graph", src)


def test_two_messages_cant_be_glued_into_one_quote():
    messages = ["Some people say heat makes", "resistance fall to zero"]
    assert locate("heat makes resistance fall", messages) is None
    assert locate("resistance fall to zero", messages) == (1, "resistance fall to zero")


def test_same_sentence():
    assert same_sentence("Voltage drives current", "voltage drives current.")
    assert not same_sentence("Voltage drives current", "Current heats the wire")
    long = "Voltage drives current and current heats the wire and the wire glows and that is how a bulb works"
    assert not same_sentence("Voltage drives current", long)


def test_long_lessons_are_checked_quickly():
    import time
    t = time.time()
    verify_quote("this sentence is nowhere to be found in the lesson at all", "word salad with the usual filler " * 500)
    assert time.time() - t < 1


@pytest.mark.parametrize("quote, source, shown", [
    ("*p gives you the value 5", "and *p gives you the value 5 stored there", "*p gives you the value 5"),
    ("& gives the address of x", "then & gives the address of x and", "& gives the address of x"),
    ("a[i] is the same as *(a + i)", "So a[i] is the same as *(a + i).", "a[i] is the same as *(a + i)"),
    ("-5 volts at the output", "It gives -5 volts at the output, always", "-5 volts at the output"),
    ("efficiency is about 50%", "the efficiency is about 50%.", "efficiency is about 50%"),
    ("current is the flow of charge", "(current is the flow of charge)", "current is the flow of charge"),
    ("printed using a[10]", "It is printed using a[10].", "printed using a[10]"),
])
def test_symbols_stay_attached_to_the_learners_words(quote, source, shown):
    assert find_quote(quote, source) == shown


def test_extra_credit_cant_come_from_words_that_already_earned_a_mark():
    from engine import Concept, Session, Turn, apply_evaluation
    said = "An address is just the number of a byte in memory, usually written in hexadecimal, and &x gives you the address where x starts"
    s = Session("Pointers in C", "kid", "college", 6)
    s.concepts = [Concept("c1", "Memory address", "d")]
    s.turns = [Turn("teacher", said + ". It's like a house number.")]
    apply_evaluation(s, {"concepts": [{"id": "c1", "status": "clear", "evidence": said}],
                         "bonus": [{"insight": "Bytes have numbers", "evidence": "the number of a byte in memory"},
                                   {"insight": "House number analogy", "evidence": "It's like a house number"}]})
    assert [b["insight"] for b in s.bonus] == ["House number analogy"]
