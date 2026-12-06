from django import forms

from .models import Reply, Topic


class TopicForm(forms.ModelForm):
    class Meta:
        model = Topic
        fields = ["title", "body"]
        labels = {"body": "Message"}
        widgets = {"body": forms.Textarea(attrs={"rows": 6})}


class ReplyForm(forms.ModelForm):
    class Meta:
        model = Reply
        fields = ["body"]
        labels = {"body": "Your reply"}
        widgets = {"body": forms.Textarea(attrs={"rows": 4})}
