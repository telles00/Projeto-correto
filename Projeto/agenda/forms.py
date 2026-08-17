from django import forms
from django.contrib.auth.forms import UserCreationForm
from django.utils import timezone
from .models import Appointment, User, APPOINTMENT_DURATION


import re


class PatientBookAppointmentForm(forms.Form):
    doctor = forms.ModelChoiceField(
        queryset=None, label="Médico Responsável", empty_label="Selecione um médico..."
    )
    start_time = forms.DateTimeField(
        widget=forms.DateTimeInput(attrs={"type": "datetime-local"}), label="Data e horário"
    )
    appointment_type = forms.ChoiceField(choices=Appointment.AppointmentType.choices, label="Tipo de agendamento")
    reason = forms.CharField(
        required=False, widget=forms.Textarea, label="Observações e alergias"
    )

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        from .models import DoctorProfile
        self.fields["doctor"].queryset = DoctorProfile.objects.select_related("user").order_by("user__first_name")

    def clean_start_time(self):
        start = self.cleaned_data["start_time"]
        doctor = self.cleaned_data.get("doctor")
        if start <= timezone.now():
            raise forms.ValidationError("O horário deve ser no futuro.")
        if doctor:
            end = start + APPOINTMENT_DURATION
            overlapping = Appointment.objects.filter(
                doctor=doctor,
                status__in=[Appointment.Status.SCHEDULED, Appointment.Status.RESCHEDULED],
                start_time__lt=end,
                end_time__gt=start,
            )
            if overlapping.exists():
                raise forms.ValidationError("Este médico não está disponível nesse horário.")
        return start
    

class DoctorBookAppointmentForm(forms.Form):
    patient = forms.ModelChoiceField(queryset=User.objects.none(), label="Paciente")
    start_time = forms.DateTimeField(
        widget=forms.DateTimeInput(attrs={"type": "datetime-local"}), label="Data e horário"
    )
    appointment_type = forms.ChoiceField(choices=Appointment.AppointmentType.choices, label="Tipo de agendamento")
    reason = forms.CharField(
        required=False, widget=forms.Textarea, label="Observações e alergias"
    )

    def __init__(self, *args, doctor=None, **kwargs):
        self.doctor = doctor
        super().__init__(*args, **kwargs)
        self.fields["patient"].queryset = User.objects.filter(role=User.Role.PATIENT).order_by("first_name")

    def clean_start_time(self):
        start = self.cleaned_data["start_time"]
        if start <= timezone.now():
            raise forms.ValidationError("O horário deve ser no futuro.")
        end = start + APPOINTMENT_DURATION
        overlapping = Appointment.objects.filter(
            doctor=self.doctor,
            status__in=[Appointment.Status.SCHEDULED, Appointment.Status.RESCHEDULED],
            start_time__lt=end,
            end_time__gt=start,
        )
        if overlapping.exists():
            raise forms.ValidationError("Este horário já está ocupado.")
        return start

class PatientSignUpForm(UserCreationForm):
    email = forms.EmailField(required=True)
    phone = forms.CharField(max_length=20, required=True, label="Telefone")
    cpf = forms.CharField(max_length=14, required=True, label="CPF")

    class Meta:
        model = User
        fields = ["email", "phone", "cpf", "username", "password1", "password2"]

    def clean_email(self):
        email = self.cleaned_data["email"]
        if User.objects.filter(email=email).exists():
            raise forms.ValidationError("An account with this email already exists.")
        return email

    def clean_cpf(self):
        cpf = self.cleaned_data["cpf"]
        if not re.match(r"^\d{3}\.\d{3}\.\d{3}-\d{2}$", cpf):
            raise forms.ValidationError("Enter CPF in the format 000.000.000-00.")
        if User.objects.filter(cpf=cpf).exists():
            raise forms.ValidationError("An account with this CPF already exists.")
        return cpf

    def save(self, commit=True):
        user = super().save(commit=False)
        user.role = User.Role.PATIENT
        user.email = self.cleaned_data["email"]
        user.phone = self.cleaned_data["phone"]
        user.cpf = self.cleaned_data["cpf"]
        if commit:
            user.save()
        return user

class BookAppointmentForm(forms.Form):
    start_time = forms.DateTimeField(
        widget=forms.DateTimeInput(attrs={"type": "datetime-local"})
    )
    reason = forms.CharField(
        required=False,
        widget=forms.Textarea(attrs={"placeholder": "Briefly describe why you're booking (optional)"})
    )

    def __init__(self, *args, doctor=None, **kwargs):
        self.doctor = doctor
        super().__init__(*args, **kwargs)

    def clean_start_time(self):
        start = self.cleaned_data["start_time"]
        if start <= timezone.now():
            raise forms.ValidationError("Appointment time must be in the future.")

        end = start + APPOINTMENT_DURATION
        overlapping = Appointment.objects.filter(
            doctor=self.doctor,
            status__in=[Appointment.Status.SCHEDULED, Appointment.Status.RESCHEDULED],
            start_time__lt=end,
            end_time__gt=start,
        )
        if overlapping.exists():
            raise forms.ValidationError("This doctor is not available at that time. Please pick another slot.")
        return start


class RescheduleForm(forms.Form):
    start_time = forms.DateTimeField(
        widget=forms.DateTimeInput(attrs={"type": "datetime-local"})
    )

    def __init__(self, *args, doctor=None, exclude_appointment=None, **kwargs):
        self.doctor = doctor
        self.exclude_appointment = exclude_appointment
        super().__init__(*args, **kwargs)

    def clean_start_time(self):
        start = self.cleaned_data["start_time"]
        if start <= timezone.now():
            raise forms.ValidationError("New time must be in the future.")

        end = start + APPOINTMENT_DURATION
        qs = Appointment.objects.filter(
            doctor=self.doctor,
            status__in=[Appointment.Status.SCHEDULED, Appointment.Status.RESCHEDULED],
            start_time__lt=end,
            end_time__gt=start,
        )
        if self.exclude_appointment:
            qs = qs.exclude(pk=self.exclude_appointment.pk)
        if qs.exists():
            raise forms.ValidationError("Doctor is not available at this time.")
        return start


class CancelForm(forms.Form):
    reason = forms.CharField(widget=forms.Textarea, required=False)