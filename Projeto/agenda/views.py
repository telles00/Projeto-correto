from django.contrib import messages
from django.contrib.auth import login
from django.contrib.auth.mixins import LoginRequiredMixin, UserPassesTestMixin
from django.db.models import Q
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views import View
from django.views.generic import ListView, FormView, CreateView
from django.views.generic import UpdateView
from django.urls import reverse_lazy
from datetime import datetime, time
from django.http import JsonResponse

from .models import User, DoctorProfile, DoctorAvailability, Appointment, AppointmentHistory, APPOINTMENT_DURATION
from .forms import PatientSignUpForm, BookAppointmentForm, DoctorBookAppointmentForm, PatientBookAppointmentForm, PatientProfileForm, DoctorAvailabilityForm, RescheduleForm, CancelForm


class PatientBookAppointmentView(LoginRequiredMixin, UserPassesTestMixin, FormView):
    """Patient-facing view: book directly from the dashboard modal."""
    template_name = "agenda/my_appointments.html"
    form_class = PatientBookAppointmentForm

    def test_func(self):
        return self.request.user.role == User.Role.PATIENT

    def form_valid(self, form):
        start = form.cleaned_data["start_time"]
        end = start + APPOINTMENT_DURATION
        appt = Appointment.objects.create(
            patient=self.request.user,
            doctor=form.cleaned_data["doctor"],
            start_time=start,
            end_time=end,
            appointment_type=form.cleaned_data["appointment_type"],
            reason=form.cleaned_data.get("reason", ""),
            status=Appointment.Status.SCHEDULED,
        )
        AppointmentHistory.objects.create(
            appointment=appt, action="booked", new_start_time=start, changed_by=self.request.user
        )
        messages.success(self.request, "Consulta agendada com sucesso.")
        return redirect("agenda:my_appointments")

    def form_invalid(self, form):
        messages.error(self.request, "Não foi possível agendar. Verifique os dados e tente novamente.")
        return redirect("agenda:my_appointments")
    

class PatientListView(LoginRequiredMixin, UserPassesTestMixin, ListView):
    """Doctor-facing view: patients this doctor has seen, with last/next visit."""
    template_name = "agenda/doctor_patients.html"
    context_object_name = "patients"
    paginate_by = 10

    def test_func(self):
        return self.request.user.role == User.Role.DOCTOR

    def get_doctor_profile(self):
        return self.request.user.doctor_profile

    def get_queryset(self):
        doctor_profile = self.get_doctor_profile()
        qs = User.objects.filter(
            role=User.Role.PATIENT, appointments__doctor=doctor_profile
        ).distinct()

        q = self.request.GET.get("q", "").strip()
        if q:
            qs = qs.filter(Q(first_name__icontains=q) | Q(last_name__icontains=q) | Q(cpf__icontains=q))

        status = self.request.GET.get("status", "")
        if status == "active":
            qs = qs.filter(is_active_patient=True)
        elif status == "inactive":
            qs = qs.filter(is_active_patient=False)

        convenio = self.request.GET.get("convenio", "")
        if convenio:
            qs = qs.filter(convenio=convenio)

        return qs.order_by("first_name")
    
    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        doctor_profile = self.get_doctor_profile()
        now = timezone.now()

        params = self.request.GET.copy()
        params.pop("page", None)
        context["querystring"] = params.urlencode()

        rows = []
        for patient in context["patients"]:
            appts = Appointment.objects.filter(patient=patient, doctor=doctor_profile)
            last_appt = appts.filter(status=Appointment.Status.COMPLETED).order_by("-start_time").first()
            next_appt = appts.filter(
                status__in=[Appointment.Status.SCHEDULED, Appointment.Status.RESCHEDULED],
                start_time__gte=now,
            ).order_by("start_time").first()
            rows.append({"patient": patient, "last_appt": last_appt, "next_appt": next_appt})

        weekday_labels = dict(DoctorAvailability.Weekday.choices)
        windows = doctor_profile.availability.order_by("weekday", "start_time")
        if windows.exists():
            context["own_schedule"] = [
                f"{weekday_labels[w.weekday]}: {w.start_time.strftime('%H:%M')}–{w.end_time.strftime('%H:%M')}"
                for w in windows
            ]
        else:
            context["own_schedule"] = None

        context["rows"] = rows
        context["book_form"] = DoctorBookAppointmentForm(doctor=doctor_profile)
        context["convenio_choices"] = User.Convenio.choices
        context["query"] = self.request.GET.get("q", "")
        context["status_filter"] = self.request.GET.get("status", "")
        context["convenio_filter"] = self.request.GET.get("convenio", "")
        return context


class BookAppointmentForDoctorView(LoginRequiredMixin, UserPassesTestMixin, FormView):
    """Doctor-facing view: book an appointment on behalf of a patient."""
    template_name = "agenda/doctor_patients.html"
    form_class = DoctorBookAppointmentForm

    def test_func(self):
        return self.request.user.role == User.Role.DOCTOR

    def get_form_kwargs(self):
        kwargs = super().get_form_kwargs()
        kwargs["doctor"] = self.request.user.doctor_profile
        return kwargs

    def form_valid(self, form):
        start = form.cleaned_data["start_time"]
        end = start + APPOINTMENT_DURATION
        appt = Appointment.objects.create(
            patient=form.cleaned_data["patient"],
            doctor=self.request.user.doctor_profile,
            start_time=start,
            end_time=end,
            appointment_type=form.cleaned_data["appointment_type"],
            reason=form.cleaned_data.get("reason", ""),
            status=Appointment.Status.SCHEDULED,
        )
        AppointmentHistory.objects.create(
            appointment=appt, action="booked", new_start_time=start, changed_by=self.request.user
        )
        messages.success(self.request, "Consulta agendada com sucesso.")
        return redirect("agenda:patient_list")

    def form_invalid(self, form):
        messages.error(self.request, "Não foi possível agendar. Verifique os dados e tente novamente.")
        return redirect("agenda:patient_list")
    
class AvailableSlotsView(LoginRequiredMixin, View):
    """JSON endpoint: returns open time slots for a doctor on a given date."""
    def get(self, request):
        doctor_id = request.GET.get("doctor_id")
        date_str = request.GET.get("date")
        exclude_id = request.GET.get("exclude")

        doctor = get_object_or_404(DoctorProfile, pk=doctor_id)
        try:
            day = datetime.strptime(date_str, "%Y-%m-%d").date()
        except (TypeError, ValueError):
            return JsonResponse({"slots": []})

        weekday = day.weekday()
        has_any_windows = doctor.availability.exists()
        windows = doctor.availability.filter(weekday=weekday)

        if has_any_windows and not windows.exists():
            return JsonResponse({"slots": []})

        ranges = [(w.start_time, w.end_time) for w in windows] if has_any_windows else [(time(8, 0), time(18, 0))]

        day_start = timezone.make_aware(datetime.combine(day, time.min))
        day_end = timezone.make_aware(datetime.combine(day, time.max))
        busy_qs = Appointment.objects.filter(
            doctor=doctor,
            status__in=[Appointment.Status.SCHEDULED, Appointment.Status.RESCHEDULED],
            start_time__gte=day_start,
            start_time__lte=day_end,
        )
        if exclude_id:
            busy_qs = busy_qs.exclude(pk=exclude_id)
        busy_starts = set(busy_qs.values_list("start_time", flat=True))

        now = timezone.now()
        slots = []
        for start_t, end_t in ranges:
            current = timezone.make_aware(datetime.combine(day, start_t))
            end_dt = timezone.make_aware(datetime.combine(day, end_t))
            while current + APPOINTMENT_DURATION <= end_dt:
                if current > now and current not in busy_starts:
                    slots.append(current.strftime("%Y-%m-%dT%H:%M"))
                current += APPOINTMENT_DURATION

        return JsonResponse({"slots": slots})
    
class SignUpView(CreateView):
    form_class = PatientSignUpForm
    template_name = "agenda/signup.html"
    success_url = "/"

    def form_valid(self, form):
        response = super().form_valid(form)
        login(self.request, self.object)
        messages.success(self.request, "Welcome! Your account has been created.")
        return response


class DashboardRedirectView(LoginRequiredMixin, View):
    """Sends each user to the right home screen after login."""
    def get(self, request):
        if request.user.role == User.Role.DOCTOR:
            return redirect("agenda:doctor_appointments")
        return redirect("agenda:my_appointments")


class MyAppointmentsView(LoginRequiredMixin, ListView):
    """Patient-facing view: their own appointments."""
    model = Appointment
    template_name = "agenda/my_appointments.html"
    context_object_name = "appointments"

    def get_queryset(self):
        return Appointment.objects.filter(patient=self.request.user).select_related("doctor__user")

    def get_context_data(self, **kwargs):
        import json
        context = super().get_context_data(**kwargs)
        context["form"] = PatientBookAppointmentForm()

        weekday_labels = dict(DoctorAvailability.Weekday.choices)
        schedules = {}
        for doctor in DoctorProfile.objects.select_related("user").all():
            windows = doctor.availability.order_by("weekday", "start_time")
            if windows.exists():
                lines = [
                    f"{weekday_labels[w.weekday]}: {w.start_time.strftime('%H:%M')}–{w.end_time.strftime('%H:%M')}"
                    for w in windows
                ]
            else:
                lines = ["Sem restrição de horário definida"]
            schedules[doctor.pk] = lines
        context["doctor_schedules_json"] = json.dumps(schedules)
        return context


class DoctorAppointmentsView(LoginRequiredMixin, UserPassesTestMixin, ListView):
    """Doctor-facing view: their patient roster."""
    model = Appointment
    template_name = "agenda/doctor_appointments.html"
    context_object_name = "appointments"
    paginate_by = 15

    def test_func(self):
        return self.request.user.role == User.Role.DOCTOR

    def get_queryset(self):
        return Appointment.objects.filter(
            doctor__user=self.request.user
        ).select_related("patient").order_by("start_time")


class DoctorListView(LoginRequiredMixin, UserPassesTestMixin, ListView):
    """Patient-facing view: browse doctors to book with."""
    model = DoctorProfile
    template_name = "agenda/doctor_list.html"
    context_object_name = "doctors"

    def test_func(self):
        return self.request.user.role == User.Role.PATIENT

    def get_queryset(self):
        return DoctorProfile.objects.select_related("user").order_by("user__first_name")


class BookAppointmentView(LoginRequiredMixin, UserPassesTestMixin, FormView):
    """Patient-facing view: book a slot with a specific doctor."""
    template_name = "agenda/book_appointment.html"
    form_class = BookAppointmentForm

    def test_func(self):
        return self.request.user.role == User.Role.PATIENT

    def get_doctor(self):
        if not hasattr(self, "doctor"):
            self.doctor = get_object_or_404(DoctorProfile, pk=self.kwargs["pk"])
        return self.doctor

    def get_form_kwargs(self):
        kwargs = super().get_form_kwargs()
        kwargs["doctor"] = self.get_doctor()
        return kwargs

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["doctor"] = self.get_doctor()
        return context

    def form_valid(self, form):
        start = form.cleaned_data["start_time"]
        end = start + APPOINTMENT_DURATION
        appt = Appointment.objects.create(
            patient=self.request.user,
            doctor=self.get_doctor(),
            start_time=start,
            end_time=end,
            reason=form.cleaned_data.get("reason", ""),
            status=Appointment.Status.SCHEDULED,
        )
        AppointmentHistory.objects.create(
            appointment=appt,
            action="booked",
            new_start_time=start,
            changed_by=self.request.user,
        )
        messages.success(self.request, "Appointment booked.")
        return redirect("agenda:my_appointments")


class PatientOwnerMixin(UserPassesTestMixin):
    """Only the patient who owns the appointment may proceed (used for reschedule)."""
    def get_object(self):
        if not hasattr(self, "appointment"):
            self.appointment = get_object_or_404(Appointment, pk=self.kwargs["pk"])
        return self.appointment

    def test_func(self):
        return self.get_object().patient_id == self.request.user.id


class PatientOrDoctorMixin(UserPassesTestMixin):
    """Either the owning patient or the assigned doctor may proceed (used for cancel)."""
    def get_object(self):
        if not hasattr(self, "appointment"):
            self.appointment = get_object_or_404(Appointment, pk=self.kwargs["pk"])
        return self.appointment

    def test_func(self):
        appt = self.get_object()
        user = self.request.user
        return appt.patient_id == user.id or appt.doctor.user_id == user.id


class RescheduleAppointmentView(LoginRequiredMixin, PatientOrDoctorMixin, FormView):
    template_name = "agenda/reschedule.html"
    form_class = RescheduleForm

    def dispatch(self, request, *args, **kwargs):
        appt = self.get_object()
        if not appt.can_be_modified():
            messages.error(request, "This appointment can no longer be rescheduled.")
            return self._redirect_home()
        return super().dispatch(request, *args, **kwargs)

    def _redirect_home(self):
        if self.request.user.role == User.Role.DOCTOR:
            return redirect("agenda:doctor_appointments")
        return redirect("agenda:my_appointments")

    def get_form_kwargs(self):
        kwargs = super().get_form_kwargs()
        appt = self.get_object()
        kwargs["doctor"] = appt.doctor
        kwargs["exclude_appointment"] = appt
        return kwargs

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["appointment"] = self.get_object()
        return context

    def form_valid(self, form):
        appt = self.get_object()
        old_start = appt.start_time
        new_start = form.cleaned_data["start_time"]
        duration = appt.end_time - appt.start_time

        appt.start_time = new_start
        appt.end_time = new_start + duration
        appt.status = Appointment.Status.RESCHEDULED
        appt.save()

        AppointmentHistory.objects.create(
            appointment=appt,
            action="rescheduled",
            old_start_time=old_start,
            new_start_time=new_start,
            changed_by=self.request.user,
        )
        messages.success(self.request, "Appointment rescheduled.")
        return self._redirect_home()


class CancelAppointmentView(LoginRequiredMixin, PatientOrDoctorMixin, FormView):
    template_name = "agenda/cancel.html"
    form_class = CancelForm

    def dispatch(self, request, *args, **kwargs):
        appt = self.get_object()
        if not appt.can_be_modified():
            messages.error(request, "This appointment can no longer be cancelled.")
            return self._redirect_home()
        return super().dispatch(request, *args, **kwargs)

    def _redirect_home(self):
        if self.request.user.role == User.Role.DOCTOR:
            return redirect("agenda:doctor_appointments")
        return redirect("agenda:my_appointments")

    def form_valid(self, form):
        appt = self.get_object()
        appt.status = Appointment.Status.CANCELLED
        appt.cancellation_reason = form.cleaned_data["reason"]
        appt.save()

        AppointmentHistory.objects.create(
            appointment=appt,
            action="cancelled",
            old_start_time=appt.start_time,
            changed_by=self.request.user,
            note=form.cleaned_data["reason"],
        )
        messages.success(self.request, "Appointment cancelled.")
        return self._redirect_home()


class MarkCompleteView(LoginRequiredMixin, UserPassesTestMixin, View):
    """Doctor-only: mark a past/current appointment as completed."""
    def get_object(self):
        return get_object_or_404(Appointment, pk=self.kwargs["pk"])

    def test_func(self):
        return self.get_object().doctor.user_id == self.request.user.id

    def post(self, request, pk):
        appt = self.get_object()
        appt.status = Appointment.Status.COMPLETED
        appt.save()
        AppointmentHistory.objects.create(
            appointment=appt, action="completed", changed_by=request.user
        )
        messages.success(request, "Appointment marked as completed.")
        return redirect("agenda:doctor_appointments")
    
class HomeView(View):
    """Public landing page for anonymous visitors; redirects logged-in users to their dashboard."""
    def get(self, request):
        if request.user.is_authenticated:
            if request.user.role == User.Role.DOCTOR:
                return redirect("agenda:doctor_appointments")
            return redirect("agenda:my_appointments")
        return render(request, "agenda/home.html")
    

class PatientProfileView(LoginRequiredMixin, UserPassesTestMixin, UpdateView):
    """Patient-facing view: edit their own profile data."""
    form_class = PatientProfileForm
    template_name = "agenda/profile.html"
    success_url = reverse_lazy("agenda:patient_profile")

    def test_func(self):
        return self.request.user.role == User.Role.PATIENT

    def get_object(self):
        return self.request.user

    def form_valid(self, form):
        messages.success(self.request, "Perfil atualizado com sucesso.")
        return super().form_valid(form)
    
class DoctorAvailabilityView(LoginRequiredMixin, UserPassesTestMixin, ListView):
    """Doctor-facing view: manage their own weekly availability windows."""
    template_name = "agenda/doctor_availability.html"
    context_object_name = "windows"

    def test_func(self):
        return self.request.user.role == User.Role.DOCTOR

    def get_queryset(self):
        return DoctorAvailability.objects.filter(doctor=self.request.user.doctor_profile)

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["form"] = DoctorAvailabilityForm()
        return context

    def post(self, request, *args, **kwargs):
        form = DoctorAvailabilityForm(request.POST)
        if form.is_valid():
            window = form.save(commit=False)
            window.doctor = request.user.doctor_profile
            window.save()
            messages.success(request, "Horário adicionado.")
        else:
            messages.error(request, "Não foi possível adicionar. Verifique os dados.")
        return redirect("agenda:doctor_availability")


class DeleteAvailabilityView(LoginRequiredMixin, UserPassesTestMixin, View):
    """Doctor-facing view: remove one of their own availability windows."""
    def test_func(self):
        return self.request.user.role == User.Role.DOCTOR

    def post(self, request, pk):
        window = get_object_or_404(DoctorAvailability, pk=pk, doctor=request.user.doctor_profile)
        window.delete()
        messages.success(request, "Horário removido.")
        return redirect("agenda:doctor_availability")