#!/usr/bin/env python
# --!-- coding: utf8 --!--

"""Tests for the spellchecker"""

from manuskript.functions import spellchecker as S


class WordListDictionary(S.BasicDictionary):
    """A dictionary that knows a fixed list of words, without any library."""

    WORDS = {"that", "cursed", "woman", "called", "the", "upper", "class",
             "don't", "a", "word"}

    def __init__(self):
        # BasicDictionary.__init__ would read and write the custom dictionary
        # in the user's data folder
        self._lang = "test"
        self._customDict = set()

    def isMisspelled(self, word):
        return word.lower() not in self.WORDS


def misspelled(text):
    return [m.getWord(text) for m in WordListDictionary().checkText(text)]


def test_checkText_finds_misspelled_words():
    assert misspelled("that woman called ") == []
    assert misspelled("that womna called ") == ["womna"]
    assert misspelled("don't call ") == ["call"]


def test_checkText_ignores_single_quotes_around_a_phrase():
    # the last word of a phrase in single quotes is not misspelled (#1358)
    assert misspelled("that 'cursed woman' called ") == []
    assert misspelled("the 'upper-class' woman ") == []

    # and a misspelled word is found, and only the word is underlined,
    # whether the quote is before or after it
    assert misspelled("that 'cursde woman' called ") == ["cursde"]
    assert misspelled("that 'cursed womna' called ") == ["womna"]
    assert misspelled("a 'wrod' ") == ["wrod"]


def test_checkText_respects_custom_words_in_quotes():
    dictionary = WordListDictionary()
    dictionary._customDict.add("manuskript")
    assert dictionary.checkText("a 'manuskript' word ") == []
