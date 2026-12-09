from django import forms

from cards.models import Printing

from .importing import MAX_UPLOAD_BYTES
from .models import Condition, Deck, DeckSlot, Finish, FormatProfile, OwnedCopy


class UploadForm(forms.Form):
    file = forms.FileField(
        label="Collection CSV",
        help_text="In ManaBox: Collection tab or a binder, then the top-right menu, then Export.",
        widget=forms.ClearableFileInput(attrs={"accept": ".csv,text/csv"}),
    )

    def clean_file(self):
        upload = self.cleaned_data["file"]
        if upload.size > MAX_UPLOAD_BYTES:
            raise forms.ValidationError("That file is larger than 20 MB.")
        return upload


class OwnedCopyForm(forms.ModelForm):
    class Meta:
        model = OwnedCopy
        fields = ["printing", "quantity", "condition", "finish", "language", "location"]
        widgets = {"quantity": forms.NumberInput(attrs={"min": 0}), "printing": forms.HiddenInput}
        labels = {"location": "Binder or deck", "printing": "Version"}
        help_texts = {"quantity": "Set to 0 to remove these copies."}

    quantity = forms.IntegerField(min_value=0)

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        card = self.instance.printing.card
        self.fields["printing"].queryset = card.printings.order_by("-released_at")
        self.fields["printing"].label_from_instance = lambda p: f"{p.set_name} ({p.set_code.upper()} #{p.collector_number})"
        self.fields["location"].widget.attrs["list"] = "binder-names"
        self.fields["printing"].required = False

    def clean_printing(self):
        return self.cleaned_data.get("printing") or self.instance.printing


class AddCopyForm(forms.Form):
    printing = forms.ModelChoiceField(queryset=Printing.objects.none())
    quantity = forms.IntegerField(min_value=1, initial=1)
    condition = forms.ChoiceField(choices=Condition.choices, initial=Condition.NM)
    finish = forms.ChoiceField(choices=Finish.choices, initial=Finish.NONFOIL)
    location = forms.CharField(max_length=100, required=False, label="Binder or box")

    def __init__(self, *args, card=None, **kwargs):
        super().__init__(*args, **kwargs)
        if card is not None:
            self.fields["printing"].queryset = card.printings.order_by("-released_at")
            self.fields["printing"].label_from_instance = lambda p: (
                f"{p.set_name} ({p.set_code.upper()} {p.collector_number})"
            )
            if card.default_printing_id:
                self.fields["printing"].initial = card.default_printing_id


class DeckForm(forms.ModelForm):
    class Meta:
        model = Deck
        fields = ["name", "format", "platform", "folder", "target_bracket", "upgrade_budget", "per_card_cap", "notes"]
        labels = {
            "platform": "Played on",
            "folder": "Folder (optional)",
            "target_bracket": "Target bracket (1–5, Commander)",
            "upgrade_budget": "Total upgrade budget ($)",
            "per_card_cap": "Max price per card ($)",
        }
        widgets = {"notes": forms.Textarea(attrs={"rows": 3})}

    def __init__(self, *args, owner=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.owner = owner
        self.fields["format"].queryset = FormatProfile.objects.all()
        self.fields["platform"].required = False
        self.fields["folder"].widget.attrs.update({"list": "folder-names", "placeholder": "e.g. Casual, Testing, Retired"})
        if not self.instance.pk:
            self.fields["format"].initial = FormatProfile.objects.filter(slug="commander").first()

    def clean(self):
        data = super().clean()
        data["platform"] = data.get("platform") or Deck.Platform.PAPER
        if data.get("format") and data["format"].arena_only:
            data["platform"] = Deck.Platform.ARENA  # Historic Brawl and the like exist only on Arena
        return data

    def clean_name(self):
        name = self.cleaned_data["name"].strip()
        clash = Deck.objects.filter(owner=self.owner, name__iexact=name).exclude(pk=self.instance.pk)
        if clash.exists():
            raise forms.ValidationError("You already have a deck with that name.")
        return name


class PasteDeckForm(forms.Form):
    MODE_NEW = "new"
    MODE_REPLACE = "replace"
    MODE_ADD = "add"

    text = forms.CharField(
        label="Decklist",
        widget=forms.Textarea(
            attrs={"rows": 16, "placeholder": "Commander\n1 Atraxa, Praetors' Voice\n\nDeck\n1 Sol Ring\n1 Command Tower\n..."}
        ),
    )
    mode = forms.ChoiceField(
        choices=[(MODE_NEW, "Create a new deck"), (MODE_REPLACE, "Replace an existing deck's cards"), (MODE_ADD, "Add to an existing deck")],
        initial=MODE_NEW,
        widget=forms.RadioSelect,
    )
    name = forms.CharField(max_length=200, required=False, label="New deck name")
    format = forms.ModelChoiceField(queryset=FormatProfile.objects.all(), required=False)
    platform = forms.ChoiceField(choices=Deck.Platform.choices, initial=Deck.Platform.PAPER, label="Played on", required=False)
    deck = forms.ModelChoiceField(queryset=Deck.objects.none(), required=False, label="Existing deck")

    def __init__(self, *args, owner=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.owner = owner
        self.fields["deck"].queryset = Deck.objects.filter(owner=owner)
        self.fields["format"].initial = FormatProfile.objects.filter(slug="commander").first()

    def clean(self):
        data = super().clean()
        mode = data.get("mode")
        if mode == self.MODE_NEW:
            name = (data.get("name") or "").strip()
            if not name:
                self.add_error("name", "Give the new deck a name.")
            elif Deck.objects.filter(owner=self.owner, name__iexact=name).exists():
                self.add_error("name", "You already have a deck with that name.")
            if not data.get("format"):
                self.add_error("format", "Pick a format.")
        elif mode in (self.MODE_REPLACE, self.MODE_ADD) and not data.get("deck"):
            self.add_error("deck", "Pick a deck.")
        return data


class AddSlotForm(forms.Form):
    name = forms.CharField(max_length=300, label="Card")
    quantity = forms.IntegerField(min_value=1, initial=1)
    board = forms.ChoiceField(choices=DeckSlot.Board.choices, initial=DeckSlot.Board.MAIN)


class SlotForm(forms.ModelForm):
    class Meta:
        model = DeckSlot
        fields = ["quantity", "board", "is_proxy", "house_rule", "finish"]
        labels = {"is_proxy": "Proxy", "house_rule": "House rule"}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["finish"].required = False  # left out: keep the card as it was

    def clean_finish(self):
        return self.cleaned_data.get("finish") or self.instance.finish or "nonfoil"
