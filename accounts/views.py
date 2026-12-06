
from django.shortcuts import render
from django.shortcuts import render,redirect
from django.contrib.auth import get_user_model
from django.contrib.auth import authenticate,login,logout
from django.contrib import messages
from django.contrib.auth.decorators import login_required
# Create your views here.
User = get_user_model()

def registration(request):
    if request.method =="POST":
        uname = request.POST['username']
        email = request.POST['email']
        pass1 = request.POST['password1']
        pass2 = request.POST['password2']

        if pass1!= pass2:
            messages.error(request,"Password dose not match ")
            return redirect('registration')
        if User.objects.filter(username = uname).exists():
            messages.error(request,"Username already taken !")
            return redirect('registration')
        my_user = User.objects.create_user(username=uname,email=email,password=pass1)
        my_user.save()
        messages.success(request,"Account created successfully !Please login .")
        return redirect('login')
    return render(request,'account/registration.html')


def user_login(request):
    if request.method == "POST":

        username = request.POST.get('username', '').strip()
        password = request.POST.get('password', '').strip()

        if not username or not password:
            messages.error(request, "Username and password are required.")
            return redirect('login')

        user = authenticate(
            request,
            username=username,
            password=password
        )

        if user is not None:
            login(request, user)

            print("\n========== LOGIN DEBUG ==========")
            print("LOGIN SUCCESS")
            print("User:", request.user)
            print("Authenticated:", request.user.is_authenticated)
            print("Session key:", request.session.session_key)
            print("Session data:", dict(request.session))
            print("=================================\n")

            messages.success(request, "Login Successful")
            return redirect('dashboard')

        messages.error(request, "Invalid username or password")
        return redirect('login')

    return render(request, 'account/login.html')


# @login_required(login_url='login')
# def user_logout(request):
#     logout(request)
#     messages.success(request,"loggesd out successfully")
#     return redirect('login')
    

