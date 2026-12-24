"""私信表单（A1）。

只收集正文 ``body``，长度与敏感词校验在 :mod:`apps.messaging.services` 完成，
失败时表单原样保留输入，方便回显错误。
"""

from django import forms


class MessageForm(forms.Form):
    body = forms.CharField(
        widget=forms.Textarea(attrs={"rows": 3, "placeholder": "输入消息…", "autocomplete": "off"}),
        label="消息内容",
        required=False,
    )


class PersonalMessageForm(MessageForm):
    username = forms.CharField(label="对方用户名", max_length=150)
